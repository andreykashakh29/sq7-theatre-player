"""Оформление программы: цвета и общий стиль (QSS).

Тёмная тема для рубки: глубокий графитовый фон, мягкие «стеклянные» карточки,
акцент режима (фиолетовый — репетиция, красный — спектакль)."""

C = {
    "bg": "#0B0D12",
    "bg2": "#0F1218",
    "card": "#141821",
    "card2": "#181D27",
    "line": "#232A36",
    "line2": "#323B4B",
    "text": "#E8EAED",
    "text2": "#AEB6C4",
    "muted": "#7C8596",
    "accent": "#6E8BFF",
    "reh": "#8B5CF6",
    "show": "#EF4444",
    "ok": "#22C55E",
    "warn": "#F59E0B",
}

STYLE = """
QWidget{background:%(bg)s;color:%(text)s;font-family:'Segoe UI Variable Text','Segoe UI',Inter,sans-serif;font-size:13px}
QMainWindow{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #0E1118,stop:1 #090B0F)}
QLabel,QCheckBox,QRadioButton{background:transparent}
QCheckBox::indicator{width:16px;height:16px;border:1px solid #4B5568;border-radius:5px;background:%(bg2)s}
QCheckBox::indicator:hover{border-color:%(accent)s}
QCheckBox::indicator:checked{background:%(accent)s;border-color:%(accent)s}
QCheckBox::indicator:disabled{border-color:#2A3140}
QToolTip{background:#1A1F2A;color:%(text)s;border:1px solid %(line2)s;border-radius:6px;padding:5px 8px}
QFrame#card{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #171C26,stop:1 #12161E);
            border:1px solid %(line)s;border-radius:14px}
QPushButton{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #222835,stop:1 #1B202A);
            border:1px solid %(line2)s;border-radius:9px;padding:6px 12px;font-weight:600;color:%(text)s}
QPushButton:hover{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #2A3241,stop:1 #222834);border-color:#46506A}
QPushButton:pressed{background:#151922;border-color:%(accent)s;padding-top:7px;padding-bottom:5px}
QPushButton:checked{background:%(accent)s;border-color:%(accent)s;color:#FFFFFF}
QPushButton:disabled{color:#4E5666;border-color:#232A36;background:#151922}
QTabWidget::pane{border:1px solid %(line)s;border-radius:12px;background:%(card)s;top:-1px}
QTabBar{background:transparent}
QTabBar::tab{background:transparent;padding:7px 11px;margin:2px 1px;color:%(text2)s;font-weight:600;border-radius:9px}
QTabBar::tab:hover{background:#1E2430;color:%(text)s}
QTabBar::tab:selected{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #F2F4F7,stop:1 #D9DEE6);color:#0B0D12}
QTreeWidget,QListWidget,QTableWidget{background:%(card)s;border:1px solid %(line)s;border-radius:12px;outline:0;
            alternate-background-color:#161B24}
QTreeWidget::item:hover,QListWidget::item:hover{background:#1A2130}
QTreeWidget::item:selected,QListWidget::item:selected{background:#264A8C;color:#FFFFFF}
QHeaderView{background:transparent}
QHeaderView::section{background:%(card)s;color:%(muted)s;border:0;border-bottom:1px solid %(line)s;
            padding:6px 4px;font-size:11px;font-weight:700}
QPlainTextEdit,QTextEdit,QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox{background:%(bg2)s;border:1px solid %(line2)s;
            border-radius:8px;padding:5px 7px;selection-background-color:%(accent)s}
QPlainTextEdit:focus,QTextEdit:focus,QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus{border-color:%(accent)s}
QComboBox::drop-down{border:0;width:22px}
QComboBox QAbstractItemView{background:#1A1F2A;border:1px solid %(line2)s;border-radius:8px;
            selection-background-color:#2B4C8F;outline:0}
QGroupBox{border:1px solid %(line)s;border-radius:12px;margin-top:14px;padding:10px 8px 8px 8px;background:%(card2)s}
QGroupBox::title{subcontrol-origin:margin;left:12px;padding:0 6px;color:%(text2)s;font-weight:700}
QSlider{background:transparent}
QSlider::groove:horizontal{height:4px;background:#2A3242;border-radius:2px}
QSlider::sub-page:horizontal{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #4F6BE8,stop:1 %(accent)s);border-radius:2px}
QSlider::handle:horizontal{background:#F2F4F7;width:14px;height:14px;margin:-5px 0;border-radius:7px;border:2px solid #0B0D12}
QSlider::handle:horizontal:hover{background:#FFFFFF;border-color:%(accent)s}
QSlider::groove:vertical{width:4px;background:#2A3242;border-radius:2px}
QSlider::add-page:vertical{background:qlineargradient(x1:0,y1:1,x2:0,y2:0,stop:0 #4F6BE8,stop:1 %(accent)s);border-radius:2px}
QSlider::handle:vertical{background:#F2F4F7;height:14px;width:14px;margin:0 -5px;border-radius:7px;border:2px solid #0B0D12}
QSplitter::handle{background:transparent}
QSplitter::handle:hover{background:#1E2430}
QScrollBar:vertical{background:transparent;width:10px;margin:2px}
QScrollBar::handle:vertical{background:#2C3444;border-radius:4px;min-height:28px}
QScrollBar::handle:vertical:hover{background:#3B4559}
QScrollBar:horizontal{background:transparent;height:10px;margin:2px}
QScrollBar::handle:horizontal{background:#2C3444;border-radius:4px;min-width:28px}
QScrollBar::handle:horizontal:hover{background:#3B4559}
QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0}
QScrollBar::add-page,QScrollBar::sub-page{background:transparent}
QMenuBar{background:transparent;color:%(text2)s}
QMenuBar::item{padding:4px 10px;border-radius:6px;background:transparent}
QMenuBar::item:selected{background:#1E2430;color:%(text)s}
QMenu{background:#151922;color:%(text)s;border:1px solid %(line2)s;border-radius:10px;padding:5px}
QMenu::item{padding:6px 22px 6px 14px;border-radius:6px}
QMenu::item:selected{background:#2B4C8F}
QMenu::separator{height:1px;background:%(line)s;margin:4px 8px}
QProgressBar{background:%(bg2)s;border:0;border-radius:3px}
QProgressBar::chunk{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #4F6BE8,stop:1 %(accent)s);border-radius:3px}
QDialog{background:%(bg)s}
""" % C

# Кнопки управления в верхней панели: (фон-градиент, текст, рамка, цвет свечения)
BTN = {
    "play": ("qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #34D873,stop:1 #1EA851)", "#04210F", "#1EA851", "#22C55E"),
    "fade": ("qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #3E3116,stop:1 #2C2310)", "#FCD34D", "#A16207", "#F59E0B"),
    "stop": ("qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #E23B3B,stop:1 #B21E1E)", "#FFFFFF", "#B21E1E", "#EF4444"),
    "reh": ("qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #9D74F8,stop:1 #7445E6)", "#FFFFFF", "#7445E6", "#8B5CF6"),
    "show": ("qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #F05252,stop:1 #C42020)", "#FFFFFF", "#C42020", "#EF4444"),
}


def btn_style(kind, checkable=False):
    bg, fg, bd, _ = BTN[kind]
    if checkable:
        return (f"QPushButton:checked{{background:{bg};color:{fg};border:1px solid {bd}}}"
                f"QPushButton:checked:hover{{border-color:#FFFFFF}}")
    return (f"QPushButton{{background:{bg};color:{fg};border:1px solid {bd}}}"
            f"QPushButton:hover{{border-color:#FFFFFF}}"
            f"QPushButton:pressed{{padding-top:7px;padding-bottom:5px}}")


def glow_color(kind, alpha=170):
    from PySide6.QtGui import QColor
    c = QColor(BTN[kind][3])
    c.setAlpha(alpha)
    return c


def mix(c1, c2, k):
    """Смешать два цвета (k=0 → c1, k=1 → c2)."""
    from PySide6.QtGui import QColor
    a, b = QColor(c1), QColor(c2)
    k = max(0.0, min(1.0, float(k)))
    return QColor(int(a.red() + (b.red() - a.red()) * k), int(a.green() + (b.green() - a.green()) * k),
                  int(a.blue() + (b.blue() - a.blue()) * k), int(a.alpha() + (b.alpha() - a.alpha()) * k))


def icon_dir():
    """Маленькие значки для стиля (крестик закрытия вкладки) — пишутся в папку настроек."""
    from .config import data_dir
    d = data_dir() / "ui"
    d.mkdir(parents=True, exist_ok=True)
    icons = {
        "close.svg": "<svg xmlns='http://www.w3.org/2000/svg' width='14' height='14'><path d='M4 4L10 10M10 4L4 10' "
                     "stroke='#AEB6C4' stroke-width='1.6' stroke-linecap='round'/></svg>",
        "up.svg": "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='6'><path d='M1 5L5 1L9 5' fill='none' "
                  "stroke='#AEB6C4' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'/></svg>",
        "down.svg": "<svg xmlns='http://www.w3.org/2000/svg' width='10' height='6'><path d='M1 1L5 5L9 1' fill='none' "
                    "stroke='#AEB6C4' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round'/></svg>",
        "close_hover.svg": "<svg xmlns='http://www.w3.org/2000/svg' width='14' height='14'><circle cx='7' cy='7' r='7' "
                           "fill='#EF4444'/><path d='M4.5 4.5L9.5 9.5M9.5 4.5L4.5 9.5' stroke='#FFFFFF' "
                           "stroke-width='1.6' stroke-linecap='round'/></svg>",
    }
    for name, svg in icons.items():
        f = d / name
        try:
            if not f.exists() or f.read_text(encoding="utf-8") != svg:
                f.write_text(svg, encoding="utf-8")
        except OSError:
            pass
    return d.as_posix()


def close_button_qss():
    d = icon_dir()
    return (f"QTabBar::close-button{{image:url('{d}/close.svg');subcontrol-position:right;margin:2px;border-radius:7px}}"
            f"QTabBar::close-button:hover{{image:url('{d}/close_hover.svg')}}")


def full_style():
    """Общий стиль плюс стрелки счётчиков и списков (картинки из папки настроек)."""
    d = icon_dir()
    return STYLE + (
        "QSpinBox,QDoubleSpinBox{padding-right:22px}"
        "QSpinBox::up-button,QDoubleSpinBox::up-button{subcontrol-origin:border;subcontrol-position:top right;width:20px;"
        "border:0;border-left:1px solid #2A3242;border-top-right-radius:8px;background:#1A1F29}"
        "QSpinBox::down-button,QDoubleSpinBox::down-button{subcontrol-origin:border;subcontrol-position:bottom right;width:20px;"
        "border:0;border-left:1px solid #2A3242;border-bottom-right-radius:8px;background:#1A1F29}"
        "QSpinBox::up-button:hover,QDoubleSpinBox::up-button:hover,QSpinBox::down-button:hover,"
        "QDoubleSpinBox::down-button:hover{background:#26304A}"
        f"QSpinBox::up-arrow,QDoubleSpinBox::up-arrow{{image:url('{d}/up.svg');width:10px;height:6px}}"
        f"QSpinBox::down-arrow,QDoubleSpinBox::down-arrow{{image:url('{d}/down.svg');width:10px;height:6px}}"
        "QSpinBox::up-arrow:disabled,QSpinBox::down-arrow:disabled,QDoubleSpinBox::up-arrow:disabled,"
        "QDoubleSpinBox::down-arrow:disabled{image:none}"
        f"QComboBox::down-arrow{{image:url('{d}/down.svg');width:10px;height:6px}}"
    )
