"""Тест 8: терминальный путь на QtAgg — РЕПРОДУКЦИЯ БАГА ИЗ ТЕРМИНАЛА.

На машине со Spyder установлен PyQt/PySide, поэтому в обычном терминале
matplotlib по умолчанию выбирает QtAgg (у Qt приоритет над Tk). Прежняя
версия библиотеки в ветке "backend уже интерактивный" трогала только
Tk-окна: у QtAgg не было ни выхода по Esc, ни фиксации размеров — окно
крупнее экрана обрезалось и figsize переписывался (10x5 -> ~3.1x1.6).

Запускается под Xvfb с QT_QPA_PLATFORM=offscreen (в песочнице нет
xcb-библиотек; логика окна от этого не зависит).
"""
import os, sys, json
for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM'):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('QtAgg')
import matplotlib.pyplot as plt
import pycasso

assert matplotlib.get_backend() == 'QtAgg'
assert not pycasso._is_static_backend(), 'QtAgg должен считаться интерактивным'

if os.path.exists('t8.json'):
    os.remove('t8.json')
pycasso.init('t8')
fig, ax = plt.subplots(figsize=(10, 5), dpi=500)   # 5000x2500 px — больше экрана 1600x1000
ax.plot([0, 1], [0, 1])
ann = pycasso.annotate('точка Q', xy=(0.5, 0.5), xytext=(0.5, 0.5))

SAVE_CALLS = []
_orig_save = pycasso._save_positions
pycasso._save_positions = lambda: (SAVE_CALLS.append(1), _orig_save())[1]

pycasso.interactive()   # терминальный путь: backend уже интерактивный

from matplotlib import _pylab_helpers
mng = fig.canvas.manager
win = mng.window

# 1) Esc подключён на ЛЮБОМ backend: key_press_event на текущем canvas
esc = getattr(fig, '_pycasso_esc_cid', None)
assert esc is not None and esc[0] is fig.canvas, \
    f'нет обработчика Esc: {esc}'

# 2) dpi вписан в экран, окно зафиксировано (setFixedSize)
Wf, Hf = (float(v) for v in fig.get_size_inches())
D = float(fig.get_dpi())
assert D < 499, f'dpi не уменьшен для вписывания: {D}'
w, h = win.width(), win.height()
sw, sh = pycasso._screen_size()
assert w <= sw and h <= sh, f'окно {w}x{h} не влезает в экран {sw}x{sh}'
assert win.minimumWidth() == win.maximumWidth() == w, \
    f'окно не зафиксировано: min={win.minimumWidth()} max={win.maximumWidth()}'
assert int(round(Wf * D)) == w, f'ширина окна {w} != figsize*dpi {int(round(Wf * D))}'
print(f'ok: dpi {500:.0f} -> {D:.0f}, окно {w}x{h} зафиксировано и влезает ({sw}x{sh})')

# 3) resize-guard: даже если оконная система перепишет дюймы по обрезанному
#    канвасу (то, что ломало раскладку), resize_event вернёт точные дюймы
fig.set_size_inches(3.0, 1.5, forward=False)   # как сделал бы mpl при обрезке
from matplotlib.backend_bases import ResizeEvent
fig.canvas.callbacks.process('resize_event', ResizeEvent('resize_event', fig.canvas))
cur = tuple(round(float(v), 2) for v in fig.get_size_inches())
assert cur == (10.0, 5.0), f'resize-guard не вернул дюймы: {cur}'
print('ok: resize-guard вернул figsize', cur)

# 4) Esc через key_press_event — ОТМЕНА (тикет 04): окно закрывается,
#    json не пишется, артисты откатываются к состоянию на входе
from matplotlib.backend_bases import KeyEvent, MouseEvent
p0 = tuple(ann.get_position())
ann.set_position((0.7, 0.7))   # правка до закрытия: должно быть откачано
ke = KeyEvent('key_press_event', fig.canvas, 'escape', 10, 10)
fig.canvas.callbacks.process('key_press_event', ke)
assert SAVE_CALLS == [], f'Esc записал json: сохранений {len(SAVE_CALLS)}'
assert not os.path.exists('t8.json'), 'Esc создал json'
assert _pylab_helpers.Gcf.get_num_fig_managers() == 0, 'окно не закрылось по Esc'
assert tuple(ann.get_position()) == p0, \
    f'Esc не откатил аннотацию: {ann.get_position()} != {p0}'
print('ok: Esc закрыл окно (QtAgg) без записи json, артист откатан')

# 5) Enter через key_press_event — сохранение (те же два механизма, тикет 04)
pycasso._reattach_figs([fig])          # окно закрыто -> менеджера нет
assert fig.canvas.manager is not None
SAVE_CALLS.clear()
pycasso.interactive()
ke = KeyEvent('key_press_event', fig.canvas, 'enter', 10, 10)
fig.canvas.callbacks.process('key_press_event', ke)
assert SAVE_CALLS == [1], f'сохранений {len(SAVE_CALLS)}, ожидался 1'
data = json.load(open('t8.json', encoding='utf-8'))['texts']
assert 'точка Q' in data, 'нет ключа в json'
print('ok: Enter сохранил json =', data['точка Q'])

# 6) обёртка plt.show установлена: после закрытия окна (block=True) dpi/размер
#    будут возвращены (сам show в offscreen не гоняем — его восстановление
#    проверяет тест 9 на TkAgg)
assert getattr(plt.show, '_pycasso_restores', False), 'plt.show не обёрнут восстановлением'

print('TEST8 OK: QtAgg-терминал — Esc отмена / Enter сохранение, размеры зафиксированы')
