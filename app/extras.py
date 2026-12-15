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

        m = mb.addMenu("Пульт")
        add(m, "Микшер SQ7: фейдеры, Mute, сцены", self.open_mixer, "F9")
        add(m, "Вызвать сцену на пульте…", self._ask_scene)
        add(m, "Переподключиться к пульту", lambda: self.sq.reconnect())

        m = mb.addMenu("Вид")
        add(m, "Большой отсчёт (F11)", self.open_big)
        self.act_big_font = add(m, "Крупный шрифт (для тёмной рубки)", self._toggle_big_font)
        self.act_big_font.setCheckable(True)
        self.act_big_font.setChecked(bool(self.cfg.get("ui_large", False)))
        add(m, "Во весь экран", lambda: self.showNormal() if self.isFullScreen() else self.showFullScreen(), "Ctrl+F11")
        self.act_anim = add(m, "Плавные анимации и подсветка", self._toggle_animations)
        self.act_anim.setCheckable(True)
        self.act_anim.setChecked(bool(self.cfg.get("animations", True)))

        m = mb.addMenu("Справка")
        add(m, "Клавиши и приёмы (F1)", lambda: __import__("app.widgets", fromlist=["HelpDialog"]).HelpDialog(self).exec())
        add(m, "Открыть папку с журналом ошибок", self.open_data_folder)
        add(m, "Проверить обновления (страница выпусков)", lambda: webbrowser.open(RELEASES_URL))
        add(m, "О программе", self.about)

    def _ask_scene(self):
        n, ok = QInputDialog.getInt(self, "Сцена SQ7", "Номер сцены (1–300):", int(self.cfg.get("last_scene", 1)), 1, 300)
        if ok:
            self.cfg["last_scene"] = n
            self.sq.recall_scene(n)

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

    def _toggle_animations(self):
        from . import anim
        on = self.act_anim.isChecked()
        self.cfg["animations"] = on
        self.cfg.save()
        anim.set_enabled(on)
        for d in self.decks.values():
            d._playing_changed(d._playing)
        self.add_log("Плавные анимации: " + ("вкл" if on else "выкл"))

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


class ExtrasMixin2:
    """Версия 0.6: кроссфейд, запись выхода, версии спектакля, отсчёт до начала, Mute на пульте."""

    def _build_extras2(self):
        self.rec_path = None
        self.rec_started = 0.0
        mb = self.menuBar()
        menus = {a.text(): a.menu() for a in mb.actions()}
        play, filem = menus["Воспроизведение"], menus["Файл"]
        a = QAction("Кроссфейд к выбранному (X)", self)
        a.triggered.connect(self.crossfade)
        play.insertAction(play.actions()[2], a)
        play.addSeparator()
        self.act_rec = QAction("● Запись выхода в файл", self)
        self.act_rec.setCheckable(True)
        self.act_rec.triggered.connect(self.toggle_record)
        play.addAction(self.act_rec)
        a = QAction("Время начала спектакля…", self)
        a.triggered.connect(self.set_show_start)
        play.addAction(a)
        first = filem.actions()[4]
        a = QAction("Сохранить версию спектакля", self)
        a.setShortcut(QKeySequence("Ctrl+Shift+V"))
        a.triggered.connect(self.save_version)
        filem.insertAction(first, a)
        self.versions_menu = QMenu("Версии спектакля", self)
        self.versions_menu.aboutToShow.connect(self._fill_versions)
        filem.insertMenu(first, self.versions_menu)
        self.rec_lbl = QLabel("")
        self.rec_lbl.setStyleSheet("color:#F87171;font-weight:700;background:transparent")
        h = self._topbar_layout
        h.insertWidget(h.count() - 2, self.rec_lbl)

    # ---------- кроссфейд
    def crossfade(self):
        """X: выбранный трек нарастает, а всё, что играет, одновременно затихает."""
        t = self._cur_track()
        if not t or not self.go_guard():
            return
        sec = float(self.cfg.get("crossfade_sec", 3.0)) or 3.0
        deck = t.post if t.post in ("A", "B") else self._free_deck()
        for d in ("A", "B"):
            if d != deck:
                self.engine.fade_out(d, sec)
        if t.scene:
            self.sq.recall_scene(t.scene)
        try:
            self._load_into(deck, t, play=False)
            self.engine.play(deck, None, fade_in=sec)
        except Exception as e:
            self.add_log(f"Кроссфейд: ошибка «{t.name}»: {e}")
            return
        self.active = deck
        if self.mode == "show" and self.show_started is None:
            self.show_started = time.monotonic()
        self.add_log(f"Кроссфейд {sec:g} с → «{t.name}» ({POST_NAME[deck]})")
        if self.cfg.get("auto_advance"):
            self.set_cursor(self.cursor + 1)

    # ---------- запись
    def toggle_record(self):
        if self.engine.rec_q is not None:
            self.engine.stop_recording()
            self.add_log(f"Запись остановлена: {self.rec_path}")
            self.rec_lbl.setText("")
            self.act_rec.setChecked(False)
            return
        base = Path.home() / "Music" / "SQ7 записи"
        try:
            base.mkdir(parents=True, exist_ok=True)
            self.rec_path = base / f"Запись_{datetime.now():%Y-%m-%d_%H-%M-%S}.wav"
            self.engine.start_recording(self.rec_path)
        except Exception as e:
            QMessageBox.warning(self, "Запись", f"Не удалось начать запись: {e}")
            self.act_rec.setChecked(False)
            return
        self.rec_started = time.monotonic()
        self.act_rec.setChecked(True)
        self.add_log(f"Запись выхода: {self.rec_path}")

    # ---------- версии спектакля
    def _versions_dir(self):
        from .config import data_dir
        name = Path(self.show_.path).stem if self.show_.path else "без_названия"
        d = data_dir() / "versions" / name
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_version(self):
        note, ok = QInputDialog.getText(self, "Версия спектакля", "Короткое описание (необязательно):")
        if not ok:
            return
        safe = "".join(c for c in note if c.isalnum() or c in " -_")[:40].strip()
        p = self._versions_dir() / f"{datetime.now():%Y-%m-%d_%H-%M}{(' ' + safe) if safe else ''}.sq7show"
        cur = self.show_.path
        self.show_.save(p)
        self.show_.path = cur
        self.add_log(f"Сохранена версия: {p.stem}")

    def _fill_versions(self):
        self.versions_menu.clear()
        vs = sorted(self._versions_dir().glob("*.sq7show"), reverse=True)[:20]
        if not vs:
            a = self.versions_menu.addAction("— нет сохранённых версий —")
            a.setEnabled(False)
        for v in vs:
            self.versions_menu.addAction(v.stem, lambda v=v: self._restore_version(v))

    def _restore_version(self, v):
        if self.mode != "reh":
            QMessageBox.information(self, "Версии", "Вернуть версию можно в режиме «Репетиция».")
            return
        if QMessageBox.question(self, "Версии", f"Открыть версию «{v.stem}»? Текущий плейлист будет заменён "
                                "(сначала сохранится как отдельная версия).") != QMessageBox.Yes:
            return
        cur = self.show_.path
        self.show_.save(self._versions_dir() / f"{datetime.now():%Y-%m-%d_%H-%M-%S} перед возвратом.sq7show")
        self._load_show(str(v))
        self.show_.path = cur
        self.cfg["last_show"] = cur
        self.add_log(f"Возвращена версия «{v.stem}»")

    # ---------- начало спектакля
    def set_show_start(self):
        t, ok = QInputDialog.getText(self, "Начало спектакля", "Время начала (ЧЧ:ММ), пусто — выключить:",
                                     QLineEdit.Normal, self.cfg.get("show_start", ""))
        if not ok:
            return
        t = t.strip()
        if t:
            try:
                datetime.strptime(t, "%H:%M")
            except ValueError:
                QMessageBox.warning(self, "Начало спектакля", "Нужно время в виде 19:00")
                return
        self.cfg["show_start"] = t
        self.cfg.save()

    def _extras2_tick(self, now):
        if self.engine.rec_q is not None:
            el = int(now - self.rec_started)
            self.rec_lbl.setText(f"● ЗАПИСЬ {el // 60}:{el % 60:02d}")
        st = self.cfg.get("show_start", "")
        if st and self.show_started is None:
            n = datetime.now()
            h, m = map(int, st.split(":"))
            start = n.replace(hour=h, minute=m, second=0, microsecond=0)
            left = int((start - n).total_seconds())
            if -3600 < left:
                sign = "до начала " if left >= 0 else "начало было "
                a = abs(left)
                self.show_timer.setText(f"{sign}{a // 3600}:{a // 60 % 60:02d}:{a % 60:02d}")
                self.show_timer.setStyleSheet("font-family:Consolas,monospace;font-size:13px;background:transparent;"
                                              f"color:{'#F59E0B' if 0 <= left < 300 else '#9AA3B2'}")

    def sync_mute(self, d, on):
        if self.cfg.get("sq_mute_sync") and int(self.cfg.get(f"sq_ch_{d}", 0) or 0):
            self.sq.mute_input(int(self.cfg[f"sq_ch_{d}"]), on)

    def drop_on_deck(self, d, path):
        """Файл, брошенный на пост: добавить в конец плейлиста и поставить на этот пост (на паузе)."""
        if self.mode != "reh":
            self.add_log("Бросать файлы на пост можно в режиме «Репетиция»")
            return
        from .model import TrackItem, AUDIO_EXT
        if Path(path).suffix.lower() not in AUDIO_EXT:
            return
        t = TrackItem.from_path(path)
        t.post = d
        self.show_.tracks.append(t)
        self.watcher.addPath(path)
        try:
            self._load_into(d, t, play=False)
        except Exception as e:
            self.add_log(f"Не удалось открыть «{t.name}»: {e}")
        self.cursor = len(self.show_.tracks) - 1
        self.refresh_playlist()
        self.add_log(f"«{t.name}» → {POST_NAME[d]} (пробел — пуск)")
        self.active = d


class ExtrasMixin3:
    """Версия 0.8: проверка перед спектаклем, клавиши [ ] для IN/OUT, переход к треку,
    заметки спектакля, ежедневная резервная копия."""

    def _build_extras3(self):
        mb = self.menuBar()
        menus = {a.text(): a.menu() for a in mb.actions()}
        a = QAction("✔ Проверка перед спектаклем…", self)
        a.setShortcut(QKeySequence("Ctrl+T"))
        a.triggered.connect(self.preshow_check)
        menus["Файл"].insertAction(menus["Файл"].actions()[0], a)
        menus["Файл"].insertSeparator(menus["Файл"].actions()[1])
        a = QAction("Перейти к треку №…", self)
        a.setShortcut(QKeySequence("Ctrl+G"))
        a.triggered.connect(self.goto_track)
        menus["Плейлист"].addAction(a)
        # вкладка «Спектакль»: заметки и сводка
        from PySide6.QtWidgets import QWidget, QVBoxLayout, QPlainTextEdit
        t = QWidget()
        v = QVBoxLayout(t)
        v.addWidget(QLabel("Заметки к спектаклю (состав, особенности площадки, что проверить):"))
        self.show_notes = QPlainTextEdit()
        self.show_notes.setPlaceholderText("Например: «2-й акт — микрофон на стойке у кулисы. Проверить батарейки.»")
        self.show_notes.textChanged.connect(lambda: setattr(self.show_, "notes", self.show_notes.toPlainText()))
        v.addWidget(self.show_notes, 1)
        self.show_stats = QLabel("")
        self.show_stats.setWordWrap(True)
        self.show_stats.setStyleSheet("color:#C3C9D4;font-size:12px")
        v.addWidget(self.show_stats)
        b = QPushButton("✔ Проверка перед спектаклем (Ctrl+T)")
        b.setStyleSheet("background:#14532D;border-color:#16A34A")
        b.clicked.connect(self.preshow_check)
        v.addWidget(b)
        self.tab_show = t
        self.tabs.insertTab(self.tabs.indexOf(self.tab_sys), t, "Спектакль")

    def _sync_show_notes(self):
        txt = getattr(self.show_, "notes", "")
        if self.show_notes.toPlainText() != txt:
            self.show_notes.blockSignals(True)
            self.show_notes.setPlainText(txt)
            self.show_notes.blockSignals(False)
        tracks = list(self.show_.all_tracks())
        total = sum(t.length for t in tracks)
        posts = sum(1 for t in tracks if t.post)
        notes = sum(1 for t in tracks if t.note.strip())
        pads = sum(1 for p in self.show_.pads if p)
        self.show_stats.setText(f"Плейлистов: {len(self.show_.playlists)} · треков: {len(tracks)} · общая длительность "
                                f"{fmt(total)} · закреплено за постами: {posts} · с заметками: {notes} · пэдов: {pads}")

    # ---------- проверка
    def preshow_check(self):
        """Проверяет всё, что может подвести на спектакле, и показывает список."""
        import shutil
        import soundfile as sf
        ok, warn, bad = [], [], []
        tracks = list(self.show_.all_tracks())
        missing, broken = [], []
        for t in tracks:
            if not Path(t.path).exists():
                missing.append(t.name)
                continue
            try:
                with sf.SoundFile(t.path) as f:
                    f.read(min(4096, f.frames))
            except Exception:
                broken.append(t.name)
        (bad if missing else ok).append(f"Файлы треков: {'не найдено ' + str(len(missing)) + ' — ' + ', '.join(missing[:5]) if missing else 'все ' + str(len(tracks)) + ' на месте'}")
        if broken:
            bad.append("Не читаются: " + ", ".join(broken[:5]))
        elif tracks:
            ok.append("Все треки открываются")
        pm = [p["name"] for p in self.show_.pads if p and not Path(p["path"]).exists()]
        (bad if pm else ok).append("Сэмплер: " + ("нет файлов — " + ", ".join(pm) if pm else "все звуки на месте"))
        if self.engine.is_alive():
            kind = "пульт SQ7" if not self.stereo else "стерео (не пульт!)"
            (ok if not self.stereo else warn).append(f"Звук: {self.engine.device_name} — {kind}")
        else:
            bad.append("Звук: устройство вывода не открыто")
        path = self.sq.path
        (ok if path in ("wifi", "lan") else warn if path == "usb" else bad).append(
            "Пульт SQ7: " + {"wifi": "связь по Wi-Fi", "lan": "связь по кабелю", "usb": "только USB-MIDI"}.get(path, "нет связи"))
        if self.mode != "show":
            warn.append("Режим «Репетиция»: перед спектаклем переключитесь в «Спектакль» (звук пойдёт в зал)")
        else:
            ok.append("Режим «Спектакль»")
        for d in ("A", "B"):
            sn = self.engine.snapshot(d)
            if self.engine.decks[d].mute:
                warn.append(f"{POST_NAME[d]}: включён Mute")
            if sn["loaded"] and sn["playing"]:
                warn.append(f"{POST_NAME[d]}: сейчас что-то играет")
        if self.master.value() < 80:
            warn.append(f"Общая громкость всего {self.master.value()}%")
        try:
            free = shutil.disk_usage(str(Path.home())).free / 1e9
            (ok if free > 2 else warn).append(f"Свободно на диске: {free:.1f} ГБ")
        except Exception:
            pass
        if not self.show_.path:
            warn.append("Спектакль не сохранён в файл (Файл → Сохранить как)")
        chains = [t.name for t in tracks if t.chain_to and not self.show_.by_uid(t.chain_to)]
        if chains:
            warn.append("Цепочки ведут на удалённые треки: " + ", ".join(chains[:5]))
        lines = ([f"<p style='color:#86EFAC'>✔ {html.escape(x)}</p>" for x in ok]
                 + [f"<p style='color:#FCD34D'>⚠ {html.escape(x)}</p>" for x in warn]
                 + [f"<p style='color:#FCA5A5'>✖ {html.escape(x)}</p>" for x in bad])
        verdict = ("<h3 style='color:#86EFAC'>Можно начинать</h3>" if not bad and not warn else
                   "<h3 style='color:#FCD34D'>Есть замечания</h3>" if not bad else
                   "<h3 style='color:#FCA5A5'>Есть проблемы — исправьте до начала</h3>")
        box = QMessageBox(self)
        box.setWindowTitle("Проверка перед спектаклем")
        box.setTextFormat(Qt.RichText)
        box.setText(verdict + "".join(lines))
        box.setStandardButtons(QMessageBox.Close)
        self.add_log(f"Проверка перед спектаклем: проблем {len(bad)}, замечаний {len(warn)}")
        if os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            box.exec()
        return ok, warn, bad

    # ---------- клавиши и переходы
    def goto_track(self):
        n, ok = QInputDialog.getInt(self, "Перейти к треку", "Номер трека:", self.cursor + 1, 1,
                                    max(1, len(self.show_.tracks)))
        if ok:
            self.set_cursor(n - 1)

    def set_point_here(self, which):
        """[ и ] в репетиции: поставить IN / OUT выбранного трека в текущую позицию его поста."""
        if self.mode != "reh":
            return
        t = self._cur_track()
        if not t:
            return
        for d in ("A", "B"):
            sn = self.engine.snapshot(d)
            if sn["uid"] == t.uid and sn["loaded"]:
                self.set_point_from_wave(d, which, sn["pos"])
                return
        self.add_log("Сначала запустите выбранный трек, потом ставьте IN/OUT клавишами [ и ]")

    def daily_backup(self, p):
        """Раз в день при открытии — резервная копия спектакля в «Версии»."""
        try:
            d = self._versions_dir()
            today = datetime.now().strftime("%Y-%m-%d")
            if not any(x.name.startswith(today) and "авто" in x.name for x in d.glob("*.sq7show")):
                import shutil
                shutil.copy2(p, d / f"{today}_00-00 авто при открытии.sq7show")
        except Exception:
            pass


# ====================================================================== версия 0.9
from PySide6.QtCore import QTimer as _QTimer
from PySide6.QtGui import QPainter as _QPainter
from PySide6.QtWidgets import (QWidget as _QWidget, QVBoxLayout as _QVBox, QGroupBox as _QGroup,
                               QListWidget as _QList, QListWidgetItem as _QItem, QSpinBox as _QSpin,
                               QGridLayout as _QGrid, QProgressBar as _QBar, QProgressDialog as _QProg)


class NightOverlay(_QWidget):
    """Ночной режим: поверх окна «умножает» цвета на тёмно-красный — экран не слепит в рубке."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.hide()

    def paintEvent(self, e):
        p = _QPainter(self)
        p.setCompositionMode(_QPainter.CompositionMode_Multiply)
        p.fillRect(self.rect(), QColor(190, 70, 60))
        p.end()


class PrompterWindow(_QWidget):
    """Окно суфлёра для второго монитора: оба поста крупно, метки, следующий трек и заметка."""

    def __init__(self, main):
        super().__init__(None, Qt.Window)
        self.main = main
        self.setWindowTitle("Суфлёр — SQ7 Theatre Player")
        self.setStyleSheet("background:#07080B;color:#E8EAED")
        v = _QVBox(self)
        v.setContentsMargins(30, 20, 30, 20)
        self.clock = QLabel()
        self.clock.setStyleSheet("font-size:22px;color:#9AA3B2;font-family:Consolas,monospace")
        self.clock.setAlignment(Qt.AlignRight)
        v.addWidget(self.clock)
        g = _QGrid()
        self.cells = {}
        for col, d in enumerate(("A", "B")):
            from .widgets import DECK_COLORS
            box = QLabel()
            box.setAlignment(Qt.AlignCenter)
            box.setWordWrap(True)
            box.setStyleSheet(f"border:2px solid {DECK_COLORS[d]['edge']};border-radius:16px;padding:16px")
            g.addWidget(box, 0, col)
            self.cells[d] = box
        v.addLayout(g, 3)
        self.next = QLabel()
        self.next.setWordWrap(True)
        self.next.setAlignment(Qt.AlignCenter)
        self.next.setStyleSheet("font-size:30px;color:#FEF3C7;border-top:1px solid #262B35;padding-top:14px")
        v.addWidget(self.next, 1)
        hint = QLabel("Esc — закрыть · F11 — во весь экран")
        hint.setStyleSheet("color:#4B5363;font-size:12px")
        v.addWidget(hint)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        elif e.key() == Qt.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def refresh(self, blink):
        m = self.main
        self.clock.setText(datetime.now().strftime("%H:%M:%S"))
        for d, box in self.cells.items():
            s = m.engine.snapshot(d)
            t = m.show_.by_uid(s["uid"]) if s["loaded"] else None
            if not t:
                box.setText(f"<div style='font-size:26px;color:#6B7385'>{POST_NAME[d]}</div>"
                            f"<div style='font-size:40px;color:#3A4150'>пусто</div>")
                continue
            left = s["out"] - s["pos"]
            state = "играет" if s["playing"] else "пауза"
            col = "#EF4444" if s["playing"] and left < 30 else "#E8EAED" if s["playing"] else "#9AA3B2"
            mk = m.next_mark(t, s["pos"])
            mk_html = ""
            if mk:
                dt = mk["t"] - s["pos"]
                mc = "#FACC15" if dt > 5 or not blink else "#07080B"
                mk_html = (f"<div style='font-size:30px;color:{mc}'>до метки «{html.escape(mk['text'])}»"
                           f"{' ⏸' if mk.get('pause') else ''}: {fmt(dt)}</div>")
            box.setText(f"<div style='font-size:26px;color:#9AA3B2'>{POST_NAME[d]} · {state}</div>"
                        f"<div style='font-size:34px;font-weight:700'>{html.escape(t.name)}</div>"
                        f"<div style='font-size:120px;font-weight:700;font-family:Consolas;color:{col}'>−{fmt(left)}</div>"
                        + mk_html)
        cur = m._cur_track()
        if cur:
            note = f"<br><span style='font-size:26px;color:#FCD34D'>{html.escape(cur.note)}</span>" if cur.note.strip() else ""
            self.next.setText(f"Далее: {m.cursor + 1}. {html.escape(cur.name)}{note}")
        else:
            self.next.setText("")


class ExtrasMixin4:
    def _build_extras4(self):
        self.prompter = None
        self.night = NightOverlay(self.centralWidget())
        self._blink = False
        mb = self.menuBar()
        menus = {a.text(): a.menu() for a in mb.actions()}
        view, filem = menus["Вид"], menus["Файл"]
        a = QAction("Окно суфлёра (второй экран)", self)
        a.setShortcut(QKeySequence("Ctrl+F12"))
        a.triggered.connect(self.open_prompter)
        view.addAction(a)
        self.act_night = QAction("Ночной режим (красный, приглушённый)", self)
        self.act_night.setCheckable(True)
        self.act_night.setShortcut(QKeySequence("Ctrl+Shift+N"))
        self.act_night.triggered.connect(self.toggle_night)
        view.addAction(self.act_night)
        first = filem.actions()[2]
        a = QAction("Перенести спектакль на флешку…", self)
        a.triggered.connect(self.export_show)
        filem.insertAction(first, a)
        a = QAction("Забрать спектакль с флешки на этот ПК…", self)
        a.triggered.connect(self.import_from_usb)
        filem.insertAction(first, a)
        # индикатор общего выхода рядом с громкостью
        from .widgets import LevelMeter
        self.out_meter = LevelMeter(height=6)
        self.out_meter.setRange(0, 100)
        self.out_meter.setFixedWidth(60)
        self.out_meter.setToolTip("Уровень на выходе программы (оба поста и сэмплер)")
        h = self._topbar_layout
        h.insertWidget(h.indexOf(self.wall), self.out_meter)
        # блок «Метки и сцена» во вкладке «Трек»
        tw = self.tabs.widget(self.tabs.indexOf(self.tr_name.parentWidget()))
        box = _QGroup("Метки в треке и сцена пульта")
        bv = _QVBox(box)
        self.mark_list = _QList()
        self.mark_list.setMaximumHeight(110)
        self.mark_list.setToolTip("Галочка — автопауза в этой метке. Двойной щелчок — переименовать.")
        self.mark_list.itemChanged.connect(self._mark_item_changed)
        self.mark_list.itemDoubleClicked.connect(self._mark_rename)
        bv.addWidget(self.mark_list)
        r = QHBoxLayout()
        self.btn_mark = QPushButton("+ Метка здесь (M)")
        self.btn_mark.clicked.connect(self.add_mark_here)
        self.btn_mark_go = QPushButton("Играть с метки")
        self.btn_mark_go.clicked.connect(self.play_from_mark)
        self.btn_mark_del = QPushButton("Удалить")
        self.btn_mark_del.clicked.connect(self.delete_mark)
        for b in (self.btn_mark, self.btn_mark_go, self.btn_mark_del):
            r.addWidget(b)
        bv.addLayout(r)
        r2 = QHBoxLayout()
        r2.addWidget(QLabel("При запуске вызвать сцену пульта №"))
        self.tr_scene = _QSpin()
        self.tr_scene.setRange(0, 300)
        self.tr_scene.setSpecialValueText("нет")
        self.tr_scene.valueChanged.connect(lambda v: self._set_opt("scene", v))
        r2.addWidget(self.tr_scene)
        r2.addStretch(1)
        bv.addLayout(r2)
        lay = tw.layout()
        lay.insertWidget(lay.count() - 1, box)
        self.track_edit_widgets += [self.btn_mark, self.btn_mark_del, self.tr_scene]

    # ---------- ночной режим, суфлёр, индикатор
    def toggle_night(self):
        on = self.act_night.isChecked()
        self.night.setGeometry(self.centralWidget().rect())
        self.night.setVisible(on)
        self.night.raise_()
        self.cfg["night"] = on

    def open_prompter(self):
        if self.prompter is None:
            self.prompter = PrompterWindow(self)
        screens = QApplication.screens()
        if len(screens) > 1:
            other = next((s for s in screens if s != self.screen()), screens[-1])
            self.prompter.setGeometry(other.geometry())
            self.prompter.showFullScreen()
        else:
            self.prompter.resize(1100, 700)
            self.prompter.show()
        self.prompter.raise_()

    def _extras4_tick(self, now):
        self._blink = not self._blink
        if self.night.isVisible():
            self.night.setGeometry(self.centralWidget().rect())
            self.night.raise_()
        self.out_meter.setValue(int(min(1.0, getattr(self.engine, "out_peak", 0.0)) * 100))
        if self.prompter is not None and self.prompter.isVisible():
            self.prompter.refresh(self._blink)
        for d, w in self.decks.items():
            s = self.engine.snapshot(d)
            t = self.show_.by_uid(s["uid"]) if s["loaded"] else None
            mk = self.next_mark(t, s["pos"]) if t else None
            if mk and s["playing"] and mk["t"] - s["pos"] <= 5:
                w.state.setText(f"до «{mk['text']}»\n{fmt(mk['t'] - s['pos'])}")
                w.state.setStyleSheet(f"color:{'#FACC15' if self._blink else '#7A6A20'};font-size:11px;font-weight:700")
                w._last = None
            elif w.state.styleSheet().endswith("font-weight:700"):
                w.state.setStyleSheet("color:#9AA3B2;font-size:11px")

    # ---------- метки
    @staticmethod
    def next_mark(t, pos):
        if not t or not t.marks:
            return None
        return next((m for m in sorted(t.marks, key=lambda m: m["t"]) if m["t"] > pos + 0.05), None)

    def _apply_marks(self, t):
        pauses = [m["t"] for m in t.marks if m.get("pause")]
        for d in ("A", "B"):
            if self.engine.decks[d].uid == t.uid:
                self.engine.set_pauses(d, pauses)
                self.decks[d].wave.set_marks(t.marks)
        self._refresh_row(self.show_.index_of(t.uid))

    def _fill_marks(self, t):
        self.mark_list.blockSignals(True)
        self.mark_list.clear()
        if t:
            for k, m in enumerate(sorted(t.marks, key=lambda m: m["t"])):
                it = _QItem(f"{fmt(m['t'], True)} · {m['text']}")
                it.setData(Qt.UserRole, m)
                it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
                it.setCheckState(Qt.Checked if m.get("pause") else Qt.Unchecked)
                self.mark_list.addItem(it)
            self.tr_scene.blockSignals(True)
            self.tr_scene.setValue(int(t.scene or 0))
            self.tr_scene.blockSignals(False)
        self.mark_list.blockSignals(False)

    def add_mark_here(self):
        if self.mode != "reh":
            return
        t = self._cur_track()
        if not t:
            return
        pos = None
        for d in ("A", "B"):
            s = self.engine.snapshot(d)
            if s["uid"] == t.uid and s["loaded"]:
                pos = s["pos"]
        if pos is None:
            self.add_log("Запустите выбранный трек и нажмите M в нужном месте")
            return
        t.marks.append({"t": round(pos, 2), "text": f"Метка {len(t.marks) + 1}", "pause": False})
        self._apply_marks(t)
        self._fill_marks(t)
        self.add_log(f"«{t.name}»: метка на {fmt(pos, True)} (галочка во вкладке «Трек» — автопауза)")

    def _mark_item_changed(self, it):
        t = self._cur_track()
        m = it.data(Qt.UserRole)
        if t and m in t.marks and self.mode == "reh":
            m["pause"] = it.checkState() == Qt.Checked
            self._apply_marks(t)

    def _mark_rename(self, it):
        t = self._cur_track()
        m = it.data(Qt.UserRole)
        if not t or m not in t.marks or self.mode != "reh":
            return
        name, ok = QInputDialog.getText(self, "Метка", "Название метки:", QLineEdit.Normal, m["text"])
        if ok and name.strip():
            m["text"] = name.strip()
            self._apply_marks(t)
            self._fill_marks(t)

    def delete_mark(self):
        t = self._cur_track()
        it = self.mark_list.currentItem()
        if t and it and self.mode == "reh":
            m = it.data(Qt.UserRole)
            if m in t.marks:
                t.marks.remove(m)
                self._apply_marks(t)
                self._fill_marks(t)

    def play_from_mark(self):
        t = self._cur_track()
        it = self.mark_list.currentItem()
        if not t or not it:
            return
        m = it.data(Qt.UserRole)
        for d in ("A", "B"):
            if self.engine.snapshot(d)["uid"] == t.uid:
                self.seek(d, m["t"])
                return
        self.start(self.cursor, from_s=m["t"])

    # ---------- флешка
    def import_from_usb(self):
        p, _ = QFileDialog.getOpenFileName(self, "Спектакль на флешке", "", "Спектакль (*.sq7show)")
        if not p:
            return
        import shutil
        src = Path(p).parent
        dst = Path.home() / "Documents" / "SQ7 спектакли" / src.name
        if dst.exists() and QMessageBox.question(self, "Спектакль", f"Папка «{dst.name}» уже есть на этом ПК. "
                                                 "Заменить её?") != QMessageBox.Yes:
            return
        files = [f for f in src.rglob("*") if f.is_file()]
        dlg = _QProg("Копирую спектакль на этот ПК…", "Отмена", 0, len(files), self)
        dlg.setWindowModality(Qt.WindowModal)
        for k, f in enumerate(files):
            if dlg.wasCanceled():
                return
            target = dst / f.relative_to(src)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, target)
            dlg.setValue(k + 1)
            QApplication.processEvents()
        self._load_show(str(dst / Path(p).name))
        self.add_log(f"Спектакль скопирован с флешки в {dst}")
