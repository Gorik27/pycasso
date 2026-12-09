"""Тест 19: Ctrl+Z / Ctrl+Y в pyplot-ветке на QtAgg (тикет 03
keyboard-history) — максимально близко к пользователю: настоящий QKeyEvent
(Ctrl+Z) постится canvas'у после входа в живой цикл событий, стиль
tests/test_qt_show_e2e.py. Esc закрывает окно и очищает историю.

Имена enum-ов берутся у того Qt-биндинга, который установлен
(PyQt5/PyQt6/PySide6; у Qt6-биндингов имена с префиксом).
"""
import os, sys, json
for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM'):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('QtAgg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import MouseEvent
import pycasso

if os.path.exists('t19.json'):
    os.remove('t19.json')
fig = pycasso.figure('t19', figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)
a = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)

pycasso.interactive()          # pyplot-ветка: drag + Esc + Ctrl+Z/Ctrl+Y
canvas = fig.canvas
canvas.draw()
hist = pycasso._editor_history


def send(name, x, y, button=1):
    ev = MouseEvent(name, canvas, x, y, button=button)
    canvas.callbacks.process(name, ev)


canvas.draw()
bb = a.get_window_extent(canvas.get_renderer())
cx, cy = bb.x0 + bb.width / 2, bb.y0 + bb.height / 2
p0 = a.get_position()
send('button_press_event', cx, cy)
send('motion_notify_event', cx + 30, cy + 20)
send('button_release_event', cx + 30, cy + 20)
p1 = a.get_position()
assert p1 != p0, 'drag не сместил текст'
assert len(hist.undo_stack) == 1, 'drag не попал в историю'

# подписка парой (canvas, cid)
cid = getattr(fig, '_pycasso_hist_cid', None)
assert isinstance(cid, tuple) and cid[0] is canvas, f'подписка: {cid!r}'

# QKeyEvent — именами установленного биндинга
try:
    from PyQt5.QtCore import QTimer, QEvent, Qt
    from PyQt5.QtGui import QKeyEvent
    from PyQt5.QtWidgets import QApplication
    KEYPRESS, KEY_Z, KEY_ESC = QEvent.KeyPress, Qt.Key_Z, Qt.Key_Escape
    KEY_RET = Qt.Key_Return
    CTRL, NOMOD = Qt.ControlModifier, Qt.NoModifier
except ImportError:
    try:
        from PyQt6.QtCore import QTimer, QEvent, Qt
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        from PySide6.QtCore import QTimer, QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
    KEYPRESS = QEvent.Type.KeyPress
    KEY_Z, KEY_ESC = Qt.Key.Key_Z, Qt.Key.Key_Escape
    KEY_RET = Qt.Key.Key_Return
    CTRL, NOMOD = Qt.KeyboardModifier.ControlModifier, \
        Qt.KeyboardModifier.NoModifier


def press_ctrl_z():
    # text='z' + ControlModifier -> matplotlib сгенерирует key 'ctrl+z'
    ev = QKeyEvent(KEYPRESS, KEY_Z, CTRL, 'z')
    QApplication.postEvent(canvas, ev)
    QTimer.singleShot(400, press_ret)


def press_ret():
    # закрытие с сохранением (Enter, тикет 04) — выходим из show
    ev = QKeyEvent(KEYPRESS, KEY_RET, NOMOD)
    QApplication.postEvent(canvas, ev)


QTimer.singleShot(600, press_ctrl_z)

plt.show(block=True)           # настоящий show из скрипта пользователя

assert a.get_position() == p0, \
    f'QKeyEvent Ctrl+Z не отменил drag: {a.get_position()} != {p0}'
# Enter закрыл окно (с сохранением, тикет 04), история очищена
assert hist.undo() is False and hist.redo() is False, \
    'история пережила закрытие окна'
assert os.path.exists('t19.json'), 'json не записан при закрытии по Enter'
data = json.load(open('t19.json', encoding='utf-8'))['texts']
assert 'текст A' in data

os.remove('t19.json')
print('TEST19 OK: pyplot-ветка QtAgg — настоящий QKeyEvent(Ctrl+Z) в живом '
      'цикле событий отменил drag; Enter закрыл окно с сохранением и '
      'очистил историю')
