"""Тест 11: перетаскивание кончика стрелки у annotate с arrowprops.

- нажатие рядом с кончиком двигает ann.xy (кончик), текст не меняется;
- нажатие на текст двигает текст, кончик не меняется;
- _save_positions пишет {'text': [...], 'tip': [...]} для аннотаций со
  стрелкой и [x, y] для текста и аннотаций без стрелки;
- новая сессия восстанавливает из json и позицию текста, и кончик;
- старый json-формат ([x, y]) остаётся совместимым (кончик не трогаем).
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.exists('t11.json'):
    os.remove('t11.json')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import CloseEvent, MouseEvent
import pycasso


def send(canvas, name, x=None, y=None, button=1):
    """Синтез события mpl (в mpl 3.11 методы canvas.*_event() убраны)."""
    if x is None:
        ev = CloseEvent(name, canvas)
    else:
        ev = MouseEvent(name, canvas, x, y, button=button)
    canvas.callbacks.process(name, ev)

pycasso.init('t11')
fig = plt.figure('t11', figsize=(6, 4), dpi=100)
ax = plt.subplot(111)
ax.plot([0, 4], [0, 16])
ax.set_xlim(0, 4)
ax.set_ylim(0, 16)

a = pycasso.annotate('точка A', xy=(1, 1), xytext=(2, 2),
                     arrowprops=dict(arrowstyle='->'))
b = pycasso.annotate('без стрелки', xy=(3, 9), xytext=(2.5, 10))
t = pycasso.text(0.5, 8, 'просто текст')
assert a.arrow_patch is not None, 'arrow_patch должен быть при arrowprops'
assert b.arrow_patch is None and t.arrow_patch is None if hasattr(t, 'arrow_patch') else True

pycasso._enable_drag_and_save()
canvas = fig.canvas
canvas.draw()  # чтобы у renderer'а были актуальные размеры


def disp(x, y):
    """data -> пиксели окна"""
    return tuple(ax.transData.transform((x, y)))


def data_of(px, py):
    """пиксели окна -> data"""
    return tuple(ax.transData.inverted().transform((px, py)))


# --- 1) drag КОНЧИКА: press в радиусе захвата (TIP_GRAB_PX=12) от (1,1) ---
tip_disp = disp(1, 1)
press = (tip_disp[0] + 3, tip_disp[1] + 3)      # внутри радиуса захвата
target = (tip_disp[0] + 30, tip_disp[1] - 20)   # куда тащим (в пикселях)
# кончик следует за курсором: xy_new = xy0 + data(target) - data(press)
dp = data_of(*press)
dt = data_of(*target)
expected_tip = (1 + dt[0] - dp[0], 1 + dt[1] - dp[1])
send(canvas, 'button_press_event', *press)
send(canvas, 'motion_notify_event', *target)
send(canvas, 'motion_notify_event', *target)
send(canvas, 'button_release_event', *target)

got = tuple(float(v) for v in a.xy)
assert abs(got[0] - expected_tip[0]) < 1e-6 and abs(got[1] - expected_tip[1]) < 1e-6, \
    f'кончик не там: {got} != {expected_tip}'
assert tuple(a.get_position()) == (2.0, 2.0), \
    f'текст не должен был сдвинуться: {a.get_position()}'
print('кончик после drag:', got)

# --- 2) drag ТЕКСТА той же аннотации: press по центру ТЕКСТА ---
# (Annotation.get_window_extent объединяет bbox текста и стрелки,
#  поэтому берём чистый bbox текста через Text.get_window_extent)
canvas.draw()
from matplotlib.text import Text as _MplText
bb = _MplText.get_window_extent(a, canvas.get_renderer())
cx, cy = (bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2
send(canvas, 'button_press_event', cx, cy)
send(canvas, 'motion_notify_event', cx + 40, cy + 25)
send(canvas, 'button_release_event', cx + 40, cy + 25)
new_text = a.get_position()
assert new_text != (2.0, 2.0), 'текст должен был сдвинуться'
assert tuple(float(v) for v in a.xy) == got, 'кончик не должен был сдвинуться'
print('текст после drag:', new_text)

# --- 3) сохранение и формат json ---
send(canvas, 'close_event')  # -> on_close -> _save_positions
raw = json.load(open('t11.json', encoding='utf-8'))
assert set(raw['точка A']) == {'text', 'tip'}, raw['точка A']
assert isinstance(raw['без стрелки'], list) and isinstance(raw['просто текст'], list), raw
assert all(abs(u - v) < 1e-9 for u, v in zip(raw['точка A']['tip'], got)), raw['точка A']
assert all(abs(u - v) < 1e-9 for u, v in zip(raw['точка A']['text'], new_text)), raw['точка A']
print('json:', json.dumps(raw, ensure_ascii=False))

# --- 4) новая сессия: восстановление и текста, и кончика ---
pycasso.init('t11')          # тот же json, сброс списка аннотаций
fig2 = plt.figure('t11b', figsize=(6, 4), dpi=100)
ax2 = plt.subplot(111)
ax2.set_xlim(0, 4)
ax2.set_ylim(0, 16)
a2 = pycasso.annotate('точка A', xy=(99, 99), xytext=(88, 88),
                      arrowprops=dict(arrowstyle='->'))
b2 = pycasso.annotate('без стрелки', xy=(3, 9), xytext=(0, 0))
assert a2.get_position() == tuple(raw['точка A']['text']), \
    f'текст не восстановлен: {a2.get_position()}'
assert all(abs(u - v) < 1e-9 for u, v in zip(a2.xy, raw['точка A']['tip'])), \
    f'кончик не восстановлен: {a2.xy}'
assert b2.get_position() == (2.5, 10.0), \
    f'позиция без стрелки не восстановлена: {b2.get_position()}'
assert all(abs(u - v) < 1e-9 for u, v in zip(b2.xy, (3, 9))), \
    f'кончик без стрелки не должен меняться: {b2.xy}'

# и через _reload_and_apply_positions (путь subprocess-режима)
a2.xy = (0, 0)
a2.set_position((0, 0))
pycasso._reload_and_apply_positions()
assert all(abs(u - v) < 1e-9 for u, v in zip(a2.xy, raw['точка A']['tip'])), \
    f'_reload_and_apply_positions не вернул кончик: {a2.xy}'
assert a2.get_position() == tuple(raw['точка A']['text'])
plt.close(fig2)

# --- 5) старый формат json: список [x, y] — кончик не трогаем ---
with open('t11old.json', 'w', encoding='utf-8') as f:
    json.dump({'старая': [1.5, 2.5]}, f, ensure_ascii=False)
pycasso.init('t11old')
fig3 = plt.figure('t11c', figsize=(6, 4), dpi=100)
ax3 = plt.subplot(111)
a3 = pycasso.annotate('старая', xy=(1, 1), arrowprops=dict(arrowstyle='->'))
assert a3.get_position() == (1.5, 2.5), \
    f'старый формат: текст не восстановлен: {a3.get_position()}'
assert all(abs(u - v) < 1e-9 for u, v in zip(a3.xy, (1, 1))), \
    f'старый формат: кончик не должен меняться: {a3.xy}'
plt.close(fig3)

os.remove('t11old.json')
print('TEST11 OK: перетаскивание и сохранение кончика стрелки работают')
