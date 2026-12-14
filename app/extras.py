"""Дополнительные возможности главного окна (версия 0.5):
меню, контекстное меню плейлиста, поиск, цветные метки, недостающие файлы и перепривязка,
печать партитуры, общая громкость, предпрослушка (PFL), часы, «Далее», защита от двойного
нажатия, дополнительные клавиши, «О программе», проверка обновлений, крупный шрифт."""
import copy
import html
import os
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QAction, QColor, QKeySequence, QDesktopServices, QFont
from PySide6.QtWidgets import (QLabel, QLineEdit, QMenu, QSlider, QHBoxLayout, QFileDialog, QMessageBox,
                               QInputDialog, QApplication, QPushButton, QCheckBox)

from .config import APP_NAME, VERSION
from .widgets import fmt, set_chip, POST_NAME

RELEASES_URL = "https://github.com/andreykashakh29/sq7-theatre-player/releases/latest"

TAG_COLORS = [("Без цвета", None), ("Красный", "#EF4444"), ("Оранжевый", "#F59E0B"), ("Жёлтый", "#EAB308"),
              ("Зелёный", "#22C55E"), ("Голубой", "#38BDF8"), ("Синий", "#6366F1"), ("Фиолетовый", "#A855F7"),
              ("Розовый", "#EC4899"), ("Серый", "#6B7280")]


class ExtrasMixin:
    # ================================================================== построение
    def _build_extras(self):
        self.undo_stack = []
        self.last_go = 0.0
        self.pfl = None
        self.pfl_uid = None
        self.recent_menu = None
        # --- верхняя панель: «Далее», часы, общая громкость
        h = self._topbar_layout
        self.next_lbl = QLabel("")
        self.next_lbl.setStyleSheet("color:#C3C9D4;font-size:12px;background:transparent")
        self.next_lbl.setMaximumWidth(230)
        self.next_lbl.setToolTip("Какой трек запустится по Enter")
        h.insertWidget(h.count() - 3, self.next_lbl)
        mv = QHBoxLayout()
        mv.setSpacing(4)
        ml = QLabel("Общая")
        ml.setStyleSheet("color:#9AA3B2;font-size:11px;background:transparent")
        self.master = QSlider(Qt.Horizontal)
        self.master.setRange(0, 120)
        self.master.setValue(int(self.cfg.get("master", 100)))
        self.master.setFixedWidth(90)
        self.master.setFocusPolicy(Qt.NoFocus)
        self.master.setToolTip("Общая громкость программы (оба поста и сэмплер)")
        self.master_lbl = QLabel("")
        self.master_lbl.setFixedWidth(34)
        self.master_lbl.setStyleSheet("color:#9AA3B2;font-size:11px;background:transparent")
        self.master.valueChanged.connect(self._master_changed)
        mv.addWidget(ml)
        mv.addWidget(self.master)
        mv.addWidget(self.master_lbl)
        h.insertLayout(h.count() - 2, mv)
        self.wall = QLabel("")
        self.wall.setStyleSheet("color:#E8EAED;font-family:Consolas,monospace;font-size:15px;background:transparent")
        self.wall.setToolTip("Текущее время")
        h.insertWidget(h.count() - 2, self.wall)
        self._master_changed(self.master.value())
        # --- поиск над плейлистом
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по названию и заметкам (Ctrl+K)…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._apply_filter)
        self.pl_info = QLabel("")
        self.pl_info.setStyleSheet("color:#9AA3B2;font-size:12px")
        sr = QHBoxLayout()
        sr.addWidget(self.search, 1)
        sr.addWidget(self.pl_info)
        lv = self._left_layout
        lv.insertLayout(lv.indexOf(self.tree), sr)
        # --- контекстное меню плейлиста
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_menu)
        # --- меню программы
        self._build_menu()
        self._apply_ui_scale()

    def _build_menu(self):
        mb = self.menuBar()
        mb.setStyleSheet("QMenuBar{background:#0E1014;color:#C3C9D4} QMenuBar::item:selected{background:#1E232C}"
                         "QMenu{background:#161A21;color:#E8EAED;border:1px solid #3A4150}"
                         "QMenu::item:selected{background:#1E3A66}")

        def add(menu, text, fn, key=None, tip=None):
            a = QAction(text, self)
            if key:
                a.setShortcut(QKeySequence(key))
                a.setShortcutContext(Qt.WindowShortcut)
            a.triggered.connect(fn)
            menu.addAction(a)
            return a

        m = mb.addMenu("Файл")
        add(m, "Новый спектакль", self.new_show)
        add(m, "Открыть спектакль…", self.open_show, "Ctrl+O")
        self.recent_menu = m.addMenu("Недавние")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        add(m, "Сохранить", self.save_show, "Ctrl+S")
        add(m, "Сохранить как…", lambda: self.save_show(as_new=True), "Ctrl+Shift+S")
        m.addSeparator()
        add(m, "Экспорт спектакля в папку…", self.export_show)
        add(m, "Печать партитуры спектакля…", self.print_cue_sheet, "Ctrl+P")
        add(m, "Найти пропавшие файлы в папке…", self.relink_folder)
        m.addSeparator()
        add(m, "Выход", self.close, "Ctrl+Q")

        m = mb.addMenu("Плейлист")
        add(m, "Папка → новый плейлист…", lambda: self._pick_folder(replace=False))
        add(m, "Добавить файлы…", self._pick_files)
        add(m, "Новый пустой плейлист", self.new_empty_playlist)
        add(m, "Переименовать плейлист…", lambda: self._rename_playlist(self.show_.current))
        m.addSeparator()
        add(m, "Дублировать трек", self.duplicate_current, "Ctrl+D")
        add(m, "Вернуть удалённый трек", self.undo_delete, "Ctrl+Z")
        add(m, "Поиск", lambda: (self.search.setFocus(), self.search.selectAll()), "Ctrl+K")
        m.addSeparator()
        add(m, "Отсортировать по номерам", self.sort_by_number)
        add(m, "Сбросить все отметки «сыгран»", self.reset_played)

        m = mb.addMenu("Воспроизведение")
        add(m, "Пуск выбранного (Enter)", lambda: self.start(self.cursor))
        add(m, "Пауза / продолжить (Пробел)", self.pause_toggle)
        add(m, "Затухание поста (F)", self.fade_active)
        add(m, "Затухание обоих постов (Shift+F)", self.fade_all)
        add(m, "Стоп всё (Esc)", self.stop_all)
        m.addSeparator()
        add(m, "Предпрослушка в наушники (P)", self.toggle_pfl)
        self.act_adv = add(m, "Курсор на следующий трек после пуска", self._toggle_adv)
        self.act_adv.setCheckable(True)
        self.act_adv.setChecked(bool(self.cfg.get("auto_advance")))
        self.act_lock = add(m, "В «Спектакле» клик по волне не перематывает", self._toggle_seek_lock)
        self.act_lock.setCheckable(True)
        self.act_lock.setChecked(bool(self.cfg.get("show_seek_lock", False)))

        m = mb.addMenu("Вид")
        add(m, "Большой отсчёт (F11)", self.open_big)
        self.act_big_font = add(m, "Крупный шрифт (для тёмной рубки)", self._toggle_big_font)
        self.act_big_font.setCheckable(True)
        self.act_big_font.setChecked(bool(self.cfg.get("ui_large", False)))
        add(m, "Во весь экран", lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen(), "Ctrl+F11")

        m = mb.addMenu("Справка")
        add(m, "Клавиши и приёмы (F1)", lambda: __import__("app.widgets", fromlist=["HelpDialog"]).HelpDialog(self).exec())
        add(m, "Открыть папку с журналом ошибок", self.open_data_folder)
        add(m, "Проверить обновления (страница выпусков)", lambda: webbrowser.open(RELEASES_URL))
        add(m, "О программе", self.about)

    # ================================================================== общая громкость
    def _master_changed(self, v):
        self.engine.master = v / 100.0
        self.master_lbl.setText(f"{v}%")
        self.master_lbl.setStyleSheet("font-size:11px;background:transparent;color:%s"
                                      % ("#F59E0B" if v > 100 else "#9AA3B2"))
        self.cfg["master"] = v

    # ================================================================== поиск и инфо
    def _apply_filter(self, text=None):
        text = (self.search.text() if text is None else text).strip().lower()
        shown = 0
        for i, t in enumerate(self.show_.tracks):
            it = self.tree.topLevelItem(i)
            if it is None:
                continue
            hide = bool(text) and text not in t.name.lower() and text not in t.note.lower() \
                and text != str(i + 1)
            it.setHidden(hide)
            shown += not hide
        self._update_pl_info(shown if text else None)

    def _update_pl_info(self, shown=None):
        tr = self.show_.tracks
        total = sum(t.length for t in tr)
        rest = sum(t.length for t in tr[self.cursor:]) if tr else 0
        txt = f"{len(tr)} тр. · {fmt(total)} · от курсора {fmt(rest)}"
        if shown is not None:
            txt = f"найдено {shown} · " + txt
        self.pl_info.setText(txt)

    # ================================================================== метки, пропавшие файлы
    def _decorate_row(self, t, it):
        missing = not Path(t.path).exists()
        if missing:
            it.setForeground(2, QColor("#F87171"))
            it.setText(2, t.name + "  · нет файла")
            it.setToolTip(2, "Файл не найден: " + t.path + "\nПравая кнопка → «Найти файл…»")
        if getattr(t, "color", None):
            it.setForeground(0, QColor(t.color))
            f = it.font(0)
            f.setBold(True)
            it.setFont(0, f)
            it.setText(0, "● " + it.text(0).lstrip("● "))
        else:
            it.setForeground(0, QColor("#E8EAED"))

    def _check_missing(self):
        miss = [t for t in self.show_.all_tracks() if not Path(t.path).exists()]
        if miss:
            self.add_log(f"Внимание: не найдено файлов — {len(miss)}. Меню «Файл → Найти пропавшие файлы».")
        return miss

    def relink_folder(self):
        miss = [t for t in self.show_.all_tracks() if not Path(t.path).exists()]
        miss += [pd for pd in self.show_.pads if pd and not Path(pd["path"]).exists()]
        if not miss:
            QMessageBox.information(self, "Файлы", "Все файлы спектакля на месте.")
            return
        d = QFileDialog.getExistingDirectory(self, "Папка, где теперь лежат треки")
        if not d:
            return
        index = {}
        for root, _, files in os.walk(d):
            for f in files:
                index.setdefault(f.lower(), os.path.join(root, f))
        found = 0
        for t in miss:
            path = t["path"] if isinstance(t, dict) else t.path
            new = index.get(Path(path).name.lower())
            if new:
                if isinstance(t, dict):
                    t["path"] = new
                else:
                    t.path = new
                    self.watcher.addPath(new)
                    self.pool.submit(self._analyze_job, t.uid, new)
                found += 1
        self.refresh_playlist()
        self.refresh_pads()
        self.add_log(f"Перепривязка: найдено {found} из {len(miss)}")
        QMessageBox.information(self, "Файлы", f"Найдено {found} из {len(miss)} файлов.")

    def relink_one(self, t):
        ext = "Аудио (*.wav *.mp3 *.flac *.ogg *.aif *.aiff *.m4a)"
        p, _ = QFileDialog.getOpenFileName(self, f"Где файл «{t.name}»?", "", ext)
        if p:
            t.path = p
            t.analyzed = False
            self.watcher.addPath(p)
            self.pool.submit(self._analyze_job, t.uid, p)
            self.refresh_playlist()

    # ================================================================== контекстное меню
    def _tree_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        i = self.tree.indexOfTopLevelItem(it)
        self.set_cursor(i)
        t = self.show_.tracks[i]
        reh = self.mode == "reh"
        m = QMenu(self)
        m.addAction("▶  Запустить", lambda: self.start(i))
        m.addAction("🎧  Предпрослушка в наушники (P)", self.toggle_pfl)
        m.addSeparator()
        if reh:
            m.addAction("Закрепить за 1 постом (1)", lambda: self.assign_post("A"))
            m.addAction("Закрепить за 2 постом (2)", lambda: self.assign_post("B"))
            m.addAction("Снять закрепление (0)", lambda: self.assign_post(None))
            cm = m.addMenu("Цветная метка")
            for name, col in TAG_COLORS:
                cm.addAction(name, lambda c=col: self._set_color(t, c))
            m.addSeparator()
            m.addAction("Открыть в Audacity", self.aud_open)
            m.addAction("Дублировать (Ctrl+D)", self.duplicate_current)
            m.addAction("Переименовать…", lambda: self._rename_track(t))
            if not Path(t.path).exists():
                m.addAction("Найти файл…", lambda: self.relink_one(t))
        m.addAction("Показать файл в папке", lambda: self.reveal(t.path))
        m.addAction("Скопировать путь к файлу", lambda: QApplication.clipboard().setText(t.path))
        if reh:
            m.addSeparator()
            m.addAction("Убрать из плейлиста (Delete)", self.delete_current)
        m.exec(self.tree.viewport().mapToGlobal(pos))

    def _set_color(self, t, col):
        t.color = col
        self._refresh_row(self.show_.index_of(t.uid))

    def _rename_track(self, t):
        name, ok = QInputDialog.getText(self, "Трек", "Название в плейлисте (файл не меняется):",
                                        QLineEdit.Normal, t.name)
        if ok and name.strip():
            t.name = name.strip()
            self._refresh_row(self.show_.index_of(t.uid))
            self._load_track_tab()

    @staticmethod
    def reveal(path):
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))
        except Exception:
            pass

    # ================================================================== плейлист: правка
    def duplicate_current(self):
        t = self._cur_track()
        if not t or self.mode != "reh":
            return
        n = copy.deepcopy(t)
        import uuid
        n.uid = uuid.uuid4().hex[:10]
        n.chain_to = None
        self.show_.tracks.insert(self.cursor + 1, n)
        if t.uid in self.analysis:
            self.analysis[n.uid] = self.analysis[t.uid]
        self.cursor += 1
        self.refresh_playlist()
        self.add_log(f"Дублирован: «{t.name}»")

    def push_undo(self, t, index, pl):
        self.undo_stack.append((copy.deepcopy(t), index, pl))
        self.undo_stack = self.undo_stack[-30:]

    def undo_delete(self):
        if not self.undo_stack or self.mode != "reh":
            return
        t, i, pl = self.undo_stack.pop()
        if pl not in self.show_.playlists:
            pl = self.show_.pl
        pl.tracks.insert(min(i, len(pl.tracks)), t)
        self.show_.current = self.show_.playlists.index(pl)
        self.cursor = min(i, len(pl.tracks) - 1)
        self.pool.submit(self._analyze_job, t.uid, t.path)
        self.refresh_playlist()
        self.add_log(f"Возвращён: «{t.name}»")

    def new_empty_playlist(self):
        from .model import Playlist
        if self.mode != "reh":
            return
        self.show_.pl.cursor = self.cursor
        self.show_.playlists.append(Playlist(f"Плейлист {len(self.show_.playlists) + 1}"))
        self.show_.current = len(self.show_.playlists) - 1
        self.cursor = 0
        self.refresh_playlist()

    def sort_by_number(self):
        from .model import sort_key
        if self.mode != "reh":
            return
        cur = self._cur_track()
        self.show_.tracks.sort(key=lambda t: sort_key(t.path))
        self.cursor = max(0, self.show_.index_of(cur.uid)) if cur else 0
        self.refresh_playlist()
        self.add_log("Плейлист отсортирован по номерам")

    def reset_played(self):
        for d in ("A", "B"):
            if not self.engine.snapshot(d)["playing"]:
                self.eject(d, quiet=True)
        self.refresh_playlist()

    def new_show(self):
        if self.mode != "reh":
            return
        if QMessageBox.question(self, "Новый спектакль", "Начать новый пустой спектакль? "
                                "Текущий сохранится, если у него есть файл.") != QMessageBox.Yes:
            return
        if self.show_.path:
            self.show_.save(self.show_.path)
        from .model import Show
        self.stop_all()
        for d in ("A", "B"):
            self.eject(d, quiet=True)
        self.show_ = Show()
        self.analysis.clear()
        self.cursor = 0
        self.refresh_playlist()
        self.refresh_pads()
        self.cfg["last_show"] = ""
        self.add_log("Новый спектакль")

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = [p for p in self.cfg.get("recent", []) if Path(p).exists()]
        if not rec:
            a = self.recent_menu.addAction("— пусто —")
            a.setEnabled(False)
        for p in rec:
            self.recent_menu.addAction(Path(p).stem, lambda p=p: self._load_show(p))

    def remember_recent(self, p):
        rec = [x for x in self.cfg.get("recent", []) if x != p]
        self.cfg["recent"] = ([p] + rec)[:10]

    # ================================================================== партитура
    def print_cue_sheet(self):
        """Партитура спектакля: HTML-страница со всеми плейлистами, открывается в браузере для печати."""
        p, _ = QFileDialog.getSaveFileName(self, "Партитура спектакля",
                                           f"Партитура_{datetime.now():%Y-%m-%d}.html", "Страница (*.html)")
        if not p:
            return
        title = Path(self.show_.path).stem if self.show_.path else "Спектакль"
        rows = []
        for pl in self.show_.playlists:
            rows.append(f"<h2>{html.escape(pl.name)}</h2><table><tr><th>№</th><th>Пост</th><th>Трек</th>"
                        f"<th>Длит.</th><th>Опции</th><th>Заметка</th></tr>")
            for i, t in enumerate(pl.tracks):
                opts = []
                if t.fade_in:
                    opts.append(f"нараст. {t.fade_in:g} с")
                if t.loop:
                    opts.append("петля")
                if t.fade_others:
                    opts.append("уводит другой")
                if t.chain_to:
                    j = next((k for k, x in enumerate(pl.tracks) if x.uid == t.chain_to), -1)
                    if j >= 0:
                        opts.append(f"→ {j + 1} через {t.chain_delay:g} с")
                post = {"A": "1", "B": "2"}.get(t.post, "")
                mark = f"<span style='color:{t.color}'>●</span> " if getattr(t, "color", None) else ""
                rows.append(f"<tr><td>{mark}{i + 1}</td><td>{post}</td><td><b>{html.escape(t.name)}</b></td>"
                            f"<td>{fmt(t.length)}</td><td>{html.escape(', '.join(opts))}</td>"
                            f"<td>{html.escape(t.note)}</td></tr>")
            rows.append("</table>")
        pads = [f"<li>Ctrl+{(k + 1) % 10 if k < 10 else '—'}: {html.escape(pd['name'])}</li>"
                for k, pd in enumerate(self.show_.pads) if pd]
        doc = f"""<!doctype html><html lang="ru"><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:24px;color:#111}}h1{{margin:0 0 4px}}
.sub{{color:#555;margin-bottom:16px}}table{{border-collapse:collapse;width:100%;margin-bottom:18px}}
th,td{{border:1px solid #bbb;padding:6px 8px;font-size:13px;vertical-align:top;text-align:left}}
th{{background:#eee}}@media print{{button{{display:none}}}}</style>
<h1>{html.escape(title)}</h1><div class="sub">Партитура звука · {datetime.now():%d.%m.%Y} · {APP_NAME} {VERSION}</div>
<button onclick="print()">Печать</button>{''.join(rows)}
{'<h2>Сэмплер</h2><ul>' + ''.join(pads) + '</ul>' if pads else ''}</html>"""
        Path(p).write_text(doc, encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        self.add_log(f"Партитура сохранена: {Path(p).name}")

    # ================================================================== предпрослушка
    def toggle_pfl(self):
        """P: прослушать выбранный трек в наушниках (отдельное устройство), зал не слышит."""
        from .audio import Engine
        if self.pfl is not None and self.pfl_uid is not None:
            self.pfl.stop("A")
            self.pfl.close()
            self.pfl, self.pfl_uid = None, None
            self.add_log("Предпрослушка выключена")
            return
        dev = self.cfg.get("pfl_device", "")
        if not dev:
            QMessageBox.information(self, "Предпрослушка", "Выберите устройство для наушников: "
                                    "«Настройки → Звук → Наушники (предпрослушка)».")
            return
        t = self._cur_track()
        if not t:
            return
        eng = Engine(self.engine.sr, self.engine.blocksize)
        if not eng.open(dev, 2):
            QMessageBox.warning(self, "Предпрослушка", "Не удалось открыть устройство наушников:\n" + eng.error)
            return
        try:
            eng.load("A", self.cache.get(t.path), t.uid, t.in_s, t.out_s, self._track_gain(t), 0.5)
            eng.set_route({"A": [1, 2], "B": [1, 2]})
            eng.play("A")
        except Exception as e:
            eng.close()
            self.add_log(f"Предпрослушка: ошибка {e}")
            return
        self.pfl, self.pfl_uid = eng, t.uid
        self.add_log(f"Предпрослушка: «{t.name}» (P — выключить)")

    # ================================================================== прочее
    def _toggle_adv(self):
        self.cfg["auto_advance"] = self.act_adv.isChecked()
        self.cfg.save()

    def _toggle_seek_lock(self):
        self.cfg["show_seek_lock"] = self.act_lock.isChecked()
        self.cfg.save()

    def _toggle_big_font(self):
        self.cfg["ui_large"] = self.act_big_font.isChecked()
        self.cfg.save()
        self._apply_ui_scale()

    def _apply_ui_scale(self):
        f = QApplication.instance().font()
        f.setPointSizeF(12.0 if self.cfg.get("ui_large") else 9.5)
        QApplication.instance().setFont(f)
        size = 16 if self.cfg.get("ui_large") else 14
        self.tree.setStyleSheet(f"QTreeWidget{{font-size:{size}px}} QTreeWidget::item{{height:{size * 2 + 6}px}}")

    def open_data_folder(self):
        from .config import data_dir
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(data_dir())))

    def about(self):
        QMessageBox.about(self, "О программе",
                          f"<b>{APP_NAME}</b> {VERSION}<br>Два поста для театрального звука, "
                          f"пульт Allen &amp; Heath SQ7, связка с Audacity.<br><br>"
                          f"Новые версии: <a href='{RELEASES_URL}'>страница выпусков на GitHub</a>")

    def go_guard(self):
        """Защита от случайного двойного Enter: второй пуск быстрее 0,35 с игнорируется."""
        now = time.monotonic()
        if now - self.last_go < 0.35:
            self.add_log("Повторный Enter слишком быстро — пропущен")
            return False
        self.last_go = now
        return True

    def _extra_key(self, e, k, fw):
        """Дополнительные клавиши. True — клавиша обработана."""
        mods = e.modifiers()
        n = len(self.show_.tracks)
        if k == Qt.Key_Home:
            self.set_cursor(0)
        elif k == Qt.Key_End:
            self.set_cursor(n - 1)
        elif k == Qt.Key_PageDown:
            self.set_cursor(self.cursor + 10)
        elif k == Qt.Key_PageUp:
            self.set_cursor(self.cursor - 10)
        elif k in (Qt.Key_Left, Qt.Key_Right) and mods & Qt.ControlModifier:
            cnt = len(self.show_.playlists)
            if cnt > 1:
                self.pl_tabs.setCurrentIndex((self.show_.current + (1 if k == Qt.Key_Right else -1)) % cnt)
        elif (k == Qt.Key_P or e.nativeVirtualKey() == 0x50) and not (mods & (Qt.ControlModifier | Qt.AltModifier)):
            self.toggle_pfl()
        else:
            return False
        return True

    def _extras_tick(self, now):
        self.wall.setText(datetime.now().strftime("%H:%M:%S"))
        nxt = self._cur_track()
        if nxt:
            post = POST_NAME.get(nxt.post, "свободный пост") if nxt.post else "свободный пост"
            fm = self.next_lbl.fontMetrics()
            self.next_lbl.setText(fm.elidedText(f"Далее: {self.cursor + 1}. {nxt.name} → {post}",
                                                Qt.ElideRight, 225))
        else:
            self.next_lbl.setText("")
        self._update_pl_info(None if not self.search.text() else sum(
            not self.tree.topLevelItem(i).isHidden() for i in range(self.tree.topLevelItemCount())))
        if self.pfl is not None and not self.pfl.snapshot("A")["playing"]:
            self.pfl.close()
            self.pfl, self.pfl_uid = None, None
