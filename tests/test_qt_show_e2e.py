"""Тест 10: e2e на QtAgg с НАСТОЯЩИМ plt.show(block=True): после входа в
цикл событий Qt на канвас (у него фокус: StrongFocus + setFocus в
менеджере) доставляются настоящие QKeyEvent — ровно то, что происходит
при нажатии клавиш пользователем в терминале.

Семантика тикета 04 keyboard-history: раунд 1 — QKeyEvent(Escape) —
ОТМЕНА (json не пишется, артисты откатаны); раунд 2 —
QKeyEvent(Return) — сохранение. В обоих раундах после закрытия окна
исходные dpi/размер возвращены.
"""
import os, sys, json
for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM'):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('QtAgg')
import matplotlib.pyplot as plt
import pycasso

if os.path.exists('t10.json'):
    os.remove('t10.json')
fig = pycasso.figure('t10', figsize=(10, 5), dpi=500)   # oversize: 5000x2500
ax = fig.add_subplot(111)
ax.plot([0, 1], [0, 1])
t1 = pycasso.text(0.2, 0.7, 'Q-подпись')

SAVE = []
_orig = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE.append(1), _orig())[1]

pycasso.interactive()          # пин: dpi вписан, окно зафиксировано, Esc подключён
assert float(fig.get_dpi()) < 499, 'oversize не вписан в экран'

# Нажатия пишутся именами того Qt-биндинга, который реально установлен
# (PyQt5, PyQt6 или PySide6): у Qt6-биндингов имена enum-ов с префиксом
# (QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier).
try:
    from PyQt5.QtCore import QTimer, QEvent, Qt
    from PyQt5.QtGui import QKeyEvent
    from PyQt5.QtWidgets import QApplication
    KEYPRESS, NOMOD = QEvent.KeyPress, Qt.NoModifier
    KEY_ESC, KEY_RET = Qt.Key_Escape, Qt.Key_Return
except ImportError:
    try:
        from PyQt6.QtCore import QTimer, QEvent, Qt
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QApplication
    except ImportError:
        from PySide6.QtCore import QTimer, QEvent, Qt
        from PySide6.QtGui import QKeyEvent
        from PySide6.QtWidgets import QApplication
    KEYPRESS, NOMOD = (QEvent.Type.KeyPress, Qt.KeyboardModifier.NoModifier)
    KEY_ESC, KEY_RET = Qt.Key.Key_Escape, Qt.Key.Key_Return

from matplotlib import _pylab_helpers


def press(key):
    ev = QKeyEvent(KEYPRESS, key, NOMOD)
    QApplication.postEvent(fig.canvas, ev)


# ===== Раунд 1: Escape — отмена ==============================================
p_t0 = tuple(t1.get_position())
t1.set_position((0.4, 0.4))    # правка до закрытия: должна быть откачана
QTimer.singleShot(600, lambda: press(KEY_ESC))
plt.show(block=True)           # настоящий show из скрипта пользователя

assert SAVE == [], f'Esc записал json: сохранений {len(SAVE)}'
assert not os.path.exists('t10.json'), 'Esc создал json'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось'
assert tuple(t1.get_position()) == p_t0, \
    f'Esc не откатил текст: {t1.get_position()} != {p_t0}'
assert float(fig.get_dpi()) == 500.0, f'dpi не восстановлен: {fig.get_dpi()}'
assert tuple(round(float(v), 4) for v in fig.get_size_inches()) == (10.0, 5.0)
print('ok 1: Esc — отмена без json, артист откатан, dpi восстановлен')

# ===== Раунд 2: Return — сохранение ==========================================
pycasso._reattach_figs([fig])  # окно закрыто -> менеджера нет
assert fig.canvas.manager is not None
SAVE.clear()
pycasso.interactive()
QTimer.singleShot(600, lambda: press(KEY_RET))
plt.show(block=True)

assert SAVE == [1], f'сохранений: {len(SAVE)}'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось'
assert float(fig.get_dpi()) == 500.0, f'dpi не восстановлен: {fig.get_dpi()}'
assert tuple(round(float(v), 4) for v in fig.get_size_inches()) == (10.0, 5.0)
data = json.load(open('t10.json', encoding='utf-8'))['texts']
assert 'Q-подпись' in data
assert not getattr(plt.show, '_pycasso_restores', False), 'plt.show не развернут'
print('ok 2: Return — json записан, dpi/размер восстановлены')
print('TEST10 OK: QtAgg e2e — plt.show(), настоящий Esc (отмена) и Return (сохранение)')
