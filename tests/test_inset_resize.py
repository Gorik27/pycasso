"""Тест 26 (тикет inset-axes 03): ресайз врезки угловыми маркерами,
мультивыделение с подписями и сохранение размера.

Без окон (синтетика mpl-событий через canvas.callbacks.process, как в
test_selection_resize.py/test_inset_drag.py): контроллер работает на
canvas-событиях и проверяется на Agg.

Покрывает .scratch/inset-axes/issues/03-inset-resize-and-docs.md:

- на рамке выделенной врезки четыре квадратных маркера того же размера,
  что у подписей, в углах заданного прямоугольника;
- потянуть каждый из четырёх маркеров: неподвижен противоположный угол
  (с точностью до 1 px), ширина и высота меняются независимо;
- Shift сохраняет соотношение w/h, без Shift оно меняется;
- сжатие ниже 5% упирается в минимум, переворот запрещён;
- size_scale пишется только при изменении и восстанавливается при
  повторном запуске; нетронутая врезка поля не получает;
- мультивыделение «врезка + подпись»: Ctrl+клик, совместный перенос,
  групповой ресайз одним коэффициентом (прямоугольник врезки и fontsize
  подписи), undo откатывает всё одним шагом;
- aspect='equal': рамка и маркеры — по заданному прямоугольнику, а не по
  видимой области осей; сохранение/восстановление точное;
- врезка за пределами осей/фигуры сохраняется и восстанавливается без
  ограничений; обычный savefig обрезает её канвасом, bbox_inches='tight'
  расширяет холст;
- врезка с явным transform не выделяется и не попадает в JSON;
- после закрытия редактора рамок/подписок не остаётся, повторный
  _enable_drag_and_save() не дублирует canvas-подписки.
"""
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _f in ('t26.json', 't26.png', 't26tight.png', 't26m.json', 't26eq.json',
           't26ob.json', 't26ob.png', 't26obtight.png'):
    if os.path.exists(_f):
        os.remove(_f)

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import CloseEvent, MouseEvent
from matplotlib.transforms import Bbox
import pycasso

PAD = 6.0  # выступ рамки за bbox (_SEL_PAD)


def send(canvas, name, x=None, y=None, button=1, key=None, buttons=None):
    if x is None:
        ev = CloseEvent(name, canvas)
    else:
        ev = MouseEvent(name, canvas, x, y, button=button, key=key,
                        buttons=buttons)
    canvas.callbacks.process(name, ev)


def close(a, b, tol=1e-9, what=''):
    a = tuple(float(v) for v in a)
    b = tuple(float(v) for v in b)
    assert len(a) == len(b), f'{what}: {a} != {b}'
    assert all(abs(x - y) <= tol for x, y in zip(a, b)), f'{what}: {a} != {b}'


def bounds(axins):
    return tuple(float(v) for v in axins._pycasso_bounds)


def rect_px(axins):
    """Заданный прямоугольник врезки в пикселях канваса."""
    parent = axins._pycasso_parent
    b = bounds(axins)
    x0, y0 = parent.transAxes.transform((b[0], b[1]))
    x1, y1 = parent.transAxes.transform((b[0] + b[2], b[1] + b[3]))
    return (min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0))


def axes_scale(ax):
    x0, y0 = ax.transAxes.transform((0, 0))
    x1, y1 = ax.transAxes.transform((1, 1))
    return abs(x1 - x0), abs(y1 - y0)


def fig_fraction_of_bounds(axins, ax):
    box = Bbox.from_bounds(*bounds(axins)).transformed(ax.transAxes)
    return tuple(box.transformed(ax.figure.transFigure.inverted()).bounds)


def handle_point(corner, r):
    """Точка нарисованного углового маркера (угол рамки: bbox + PAD)."""
    x, y, w, h = r
    cx = x - PAD if 'w' in corner else x + w + PAD
    cy = y - PAD if 'n' in corner else y + h + PAD
    return cx, cy


def center_of_rect(r):
    return r[0] + r[2] / 2, r[1] + r[3] / 2


def empty_point_of(axins):
    """Точка внутри врезки, далеко от угловых маркеров и её содержимого."""
    r = rect_px(axins)
    return r[0] + r[2] * 0.9, r[1] + r[3] * 0.9


def bbox_of(art):
    canvas = art.figure.canvas
    canvas.draw()
    bb = art.get_window_extent(canvas.get_renderer())
    return (bb.x0, bb.y0, bb.width, bb.height)


def pos_px(art):
    art.figure.canvas.draw()
    return tuple(float(v) for v in
                 art.get_transform().transform(art.get_position()))


def drag(canvas, x0, y0, dx, dy, key=None):
    send(canvas, 'button_press_event', x0, y0, key=key)
    send(canvas, 'motion_notify_event', x0 + dx, y0 + dy, key=key)
    send(canvas, 'button_release_event', x0 + dx, y0 + dy, key=key)


def click(canvas, x, y, key=None):
    send(canvas, 'button_press_event', x, y, key=key)
    send(canvas, 'button_release_event', x, y, key=key)


# ===========================================================================
# Сцена 1: одиночная врезка, маркеры, свободный/Shift-ресайз, минимум,
# сохранение, мультивыделение с подписью.
# ===========================================================================
pycasso.init('t26')
fig = plt.figure('t26', figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)

text = pycasso.text(1.0, 1.0, 'подпись', fontsize=10)
zoom = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax, name='zoom')
static = pycasso.inset_axes([0.10, 0.10, 0.15, 0.15], ax=ax, name='static')
locked = pycasso.inset_axes([0.02, 0.02, 0.06, 0.06], ax=ax, name='locked',
                            transform=ax.transData)

pycasso._enable_drag_and_save()
canvas = fig.canvas
canvas.draw()
ctl = getattr(fig, '_pycasso_selection', None)
assert ctl is not None, 'контроллер выделения не создан'

SNAP = pycasso._snapshot_annotation_state()


def reset_state():
    pycasso._restore_annotation_state(SNAP)
    ctl._sync_all()
    canvas.draw()
    ctl.model.selection = []
    ctl._refresh_frames()
    pycasso._editor_history.reset()


def oid_of(obj):
    for oid, art in ctl.arts.items():
        if art is obj:
            return oid
    for oid, axins in ctl.insets.items():
        if axins is obj:
            return oid
    return None


oid_zoom = oid_of(zoom)
assert oid_zoom is not None and zoom in ctl.insets.values(), \
    'врезка не попала в контроллер'
assert locked not in ctl.insets.values(), \
    'врезка с явным transform попала в контроллер'

# --- 1) маркеры: четыре, того же размера, в углах заданного прямоугольника -
click(canvas, *empty_point_of(zoom))
assert ctl.model.selection == [oid_zoom], ctl.model.selection
fr = ctl.frames.get(oid_zoom)
assert fr is not None and fr['rect'].get_visible(), 'рамка врезки не видна'
assert set(fr['handles']) == {'nw', 'ne', 'sw', 'se'}, fr['handles']
r0 = rect_px(zoom)
for name, hp in fr['handles'].items():
    assert hp.get_visible(), f'маркер {name} не виден'
    close((hp.get_width(), hp.get_height()),
          (pycasso._SEL_HANDLE_SIZE, pycasso._SEL_HANDLE_SIZE),
          what='размер маркера')
    cx, cy = hp.get_bbox().bounds[0] + hp.get_width() / 2, \
        hp.get_bbox().bounds[1] + hp.get_height() / 2
    hx, hy = handle_point(name, r0)
    close((cx, cy), (hx, hy), tol=0.5, what=f'маркер {name} не в углу рамки')
# видимая область врезки не путается с заданным прямоугольником
close(fr['rect'].get_bbox().bounds,
      (r0[0] - PAD, r0[1] - PAD, r0[2] + 2 * PAD, r0[3] + 2 * PAD),
      tol=0.5, what='рамка не по заданному прямоугольнику')
print('ok 1: четыре маркера в углах рамки врезки, размер как у подписей')

# --- 2) свободный ресайз всеми четырьмя углами ---------------------------
# Тянем за маркер; каждая сторона меняется независимо, неподвижен
# противоположный угол (в пикселях канваса).
CASES = {
    'se': (35, 22),
    'sw': (-30, 18),
    'ne': (28, -20),
    'nw': (-24, -16),
}
for corner, (dx, dy) in CASES.items():
    reset_state()
    click(canvas, *empty_point_of(zoom))
    b0 = bounds(zoom)
    r = rect_px(zoom)
    hp = handle_point(corner, r)
    drag(canvas, hp[0], hp[1], dx, dy)
    r1 = rect_px(zoom)
    # ожидаемый прямоугольник: тянется только сторона (стороны) угла
    ex = r[0] + dx if 'w' in corner else r[0]
    ey = r[1] + dy if 'n' in corner else r[1]
    ew = r[2] - dx if 'w' in corner else (r[2] + dx if 'e' in corner
                                          else r[2])
    eh = r[3] - dy if 'n' in corner else (r[3] + dy if 's' in corner
                                          else r[3])
    close(r1, (ex, ey, ew, eh), tol=1.0, what=f'угол {corner}: прямоугольник')
    # противоположный угол неподвижен (точность 1 px)
    ax0 = r[0] + (r[2] if 'w' in corner else 0)
    ay0 = r[1] + (r[3] if 'n' in corner else 0)
    ax1 = r1[0] + (r1[2] if 'w' in corner else 0)
    ay1 = r1[1] + (r1[3] if 'n' in corner else 0)
    close((ax1, ay1), (ax0, ay0), tol=1.0,
          what=f'угол {corner}: неподвижный угол')
    # изменение применилось к осям и к рамке
    canvas.draw()
    close(zoom.get_position().bounds, fig_fraction_of_bounds(zoom, ax),
          tol=1e-9, what=f'угол {corner}: draw показывает новый прямоугольник')
    x, y, w, h = rect_px(zoom)
    close(fr['rect'].get_bbox().bounds,
          (x - PAD, y - PAD, w + 2 * PAD, h + 2 * PAD), tol=0.5,
          what=f'угол {corner}: рамка/маркеры не перерисованы')
print('ok 2: свободный ресайз всеми четырьмя маркерами, противоположный '
      'угол неподвижен')

# --- 2b) ширина и высота независимы ---------------------------------------
reset_state()
click(canvas, *empty_point_of(zoom))
r = rect_px(zoom)
hp = handle_point('se', r)
drag(canvas, hp[0], hp[1], 40, 0)          # только по x
r_x = rect_px(zoom)
close((r_x[3],), (r[3],), tol=1e-6, what='горизонтальный drag изменил высоту')
assert abs(r_x[2] - (r[2] + 40)) <= 1.0, (r, r_x)
reset_state()
click(canvas, *empty_point_of(zoom))
r = rect_px(zoom)
hp = handle_point('se', r)
drag(canvas, hp[0], hp[1], 0, 30)          # только по y
r_y = rect_px(zoom)
close((r_y[2],), (r[2],), tol=1e-6, what='вертикальный drag изменил ширину')
assert abs(r_y[3] - (r[3] + 30)) <= 1.0, (r, r_y)
print('ok 2b: ширина и высота меняются независимо')

# --- 3) Shift сохраняет соотношение сторон, без Shift — нет ----------------
reset_state()
click(canvas, *empty_point_of(zoom))
r = rect_px(zoom)
ratio0 = r[2] / r[3]
hp = handle_point('se', r)
drag(canvas, hp[0], hp[1], 60, 10, key='shift')
r_shift = rect_px(zoom)
assert abs((r_shift[2] / r_shift[3]) - ratio0) <= 1e-6, \
    f'Shift сломал пропорции: {ratio0} -> {r_shift[2] / r_shift[3]}'
# общий коэффициент = max по сторонам (x здесь доминирует)
f_expected = max((r[2] + 60) / r[2], (r[3] + 10) / r[3])
assert abs(r_shift[2] / r[2] - f_expected) <= 0.02, \
    f'Shift-коэффициент не тот: {r_shift[2] / r[2]} != {f_expected}'
reset_state()
click(canvas, *empty_point_of(zoom))
r = rect_px(zoom)
hp = handle_point('se', r)
drag(canvas, hp[0], hp[1], 60, 10)
r_free = rect_px(zoom)
assert abs((r_free[2] / r_free[3]) - ratio0) > 0.01, \
    'без Shift пропорции не должны сохраняться'
print('ok 3: Shift сохраняет w/h, свободный ресайз — меняет')

# --- 4) минимум 5% по каждой стороне и запрет переворота ------------------
reset_state()
click(canvas, *empty_point_of(zoom))
b0 = bounds(zoom)
r = rect_px(zoom)
hp = handle_point('se', r)
# тянем далеко за противоположный угол: размер должен упереться в минимум,
# а не перевернуться
drag(canvas, hp[0], hp[1], -(r[2] + 80), -(r[3] + 80))
b1 = bounds(zoom)
assert abs(b1[2] - 0.05) <= 1e-6 and abs(b1[3] - 0.05) <= 1e-6, \
    f'минимум 0.05 не сработал: {b1}'
# неподвижен угол nw (меньшие x,y) — прямоугольник не перевернулся
close((b1[0], b1[1]), (b0[0], b0[1]), tol=1e-6,
      what='при упоре в минимум сдвинулся неподвижный угол')
r_min = rect_px(zoom)
aw, ah = axes_scale(ax)
close((r_min[2], r_min[3]), (0.05 * aw, 0.05 * ah), tol=0.5,
      what='минимум в пикселях не 5% осей')
# второй угол тоже не переворачивается (перетащили далеко в плюс)
reset_state()
click(canvas, *empty_point_of(zoom))
b0 = bounds(zoom)
r = rect_px(zoom)
hp = handle_point('se', r)
drag(canvas, hp[0], hp[1], -(r[2] * 3), -(r[3] * 3))
b1 = bounds(zoom)
assert b1[2] >= 0.05 - 1e-9 and b1[3] >= 0.05 - 1e-9, b1
close((b1[0], b1[1]), (b0[0], b0[1]), tol=1e-6,
      what='переворот: прямоугольник уехал в другую сторону')
# Shift при пересечении якоря по обеим сторонам: тоже минимум и без
# перескока на другую сторону (иначе abs() в коэффициенте дал бы рост).
reset_state()
click(canvas, *empty_point_of(zoom))
b0 = bounds(zoom)
r = rect_px(zoom)
hp = handle_point('se', r)
drag(canvas, hp[0], hp[1], -(r[2] + 80), -(r[3] + 80), key='shift')
b1 = bounds(zoom)
assert abs(b1[2] - 0.05) <= 1e-6 and abs(b1[3] - 0.05) <= 1e-6, \
    f'Shift-пересечение якоря: не минимум 0.05: {b1}'
close((b1[0], b1[1]), (b0[0], b0[1]), tol=1e-6,
      what='Shift-пересечение якоря: сдвинулся неподвижный угол')
close((b1[2] / b1[3],), (b0[2] / b0[3],), tol=1e-6,
      what='Shift-пересечение якоря: пропорции не сохранены')
# Минимум пропорционального Shift — от родительских осей (min_w/min_h),
# а не 5% ТЕКУЩЕГО размера: врезка шире осей должна дойти до 5% осей.
model = pycasso._SelectionModel()
model.set_geometry('wide', 0, 0, 400, 400, 0, 0, kind='inset',
                   min_w=10, min_h=10)
model.selection = ['wide']
model.begin_inset_resize('wide', 'se', 0, 0, proportional=True)
model.pointer_move(-1000, -1000)
wide = model.objects['wide']
close((wide['w'], wide['h']), (10, 10), tol=1e-9,
      what='Shift-минимум считается от осей, а не от текущего размера')
print('ok 4: минимум 0.05 и запрет переворота')

# --- 5) сохранение size_scale: пишется только при изменении ---------------
reset_state()
click(canvas, *empty_point_of(zoom))
r0 = rect_px(zoom)
b0 = bounds(zoom)
hp = handle_point('se', r0)
drag(canvas, hp[0], hp[1], 30, 20)
b1 = bounds(zoom)
assert abs(b1[2] - b0[2]) > 1e-3 and abs(b1[3] - b0[3]) > 1e-3, b1
expected_scale = [b1[2] / b0[2], b1[3] / b0[3]]
fig._pycasso_close_save = True
send(canvas, 'close_event')
raw = json.load(open('t26.json', encoding='utf-8'))
ins = raw['insets']
assert 'zoom' in ins and 'static' in ins, sorted(ins)
close(ins['zoom']['size_scale'], expected_scale, tol=1e-9,
      what='size_scale в json')
assert 'size_scale' not in ins['static'], ins['static']
assert 'locked' not in ins, 'врезка с явным transform попала в json'
# offset — смещение в долях осей относительно base (0.55, 0.55)
close(ins['zoom']['offset'], (b1[0] - 0.55, b1[1] - 0.55), tol=1e-6,
      what='offset в json')
assert not [p for p in fig.artists if getattr(p, '_pycasso_frame', False)], \
    'рамки остались в fig.artists после закрытия'
print('ok 5: size_scale пишется при изменении, не пишется для нетронутой')

# --- 6) повторный запуск воспроизводит прямоугольник ----------------------
pycasso.init('t26')
fig2 = plt.figure(figsize=(6, 4), dpi=100)
ax2 = fig2.add_subplot(111)
ax2.set_xlim(0, 6)
ax2.set_ylim(0, 4)
z2 = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax2, name='zoom')
st2 = pycasso.inset_axes([0.10, 0.10, 0.15, 0.15], ax=ax2, name='static')
close(z2._pycasso_bounds, (b1[0], b1[1], b1[2], b1[3]), tol=1e-9,
      what='восстановленный прямоугольник после перезапуска')
close(st2._pycasso_bounds, (0.10, 0.10, 0.15, 0.15), tol=1e-9,
      what='нетронутая врезка после перезапуска')
fig2.canvas.draw()
close(z2.get_position().bounds, fig_fraction_of_bounds(z2, ax2), tol=1e-9,
      what='врезка построена по сохранённому size_scale')
plt.close(fig2)
print('ok 6: повторный запуск воспроизводит size_scale')

# --- 7) мультивыделение «врезка + подпись» --------------------------------
pycasso.init('t26m')
fig3 = plt.figure(figsize=(6, 4), dpi=100)
ax3 = fig3.add_subplot(111)
ax3.set_xlim(0, 6)
ax3.set_ylim(0, 4)
text3 = pycasso.text(1.0, 1.0, 'вместе', fontsize=10)
zoom3 = pycasso.inset_axes([0.55, 0.55, 0.30, 0.30], ax=ax3, name='zoom')
pycasso._enable_drag_and_save()
canvas3 = fig3.canvas
canvas3.draw()
ctl3 = getattr(fig3, '_pycasso_selection')
oid_text, oid_zoom3 = None, None
for oid, art in ctl3.arts.items():
    if art is text3:
        oid_text = oid
for oid, axins in ctl3.insets.items():
    if axins is zoom3:
        oid_zoom3 = oid

# Ctrl+клик по врезке добавляет её к выделенной подписи
click(canvas3, *center_of_rect(bbox_of(text3)))
assert ctl3.model.selection == [oid_text], ctl3.model.selection
click(canvas3, *empty_point_of(zoom3), key='control')
assert set(ctl3.model.selection) == {oid_text, oid_zoom3}, \
    f'Ctrl+клик по врезке не собрал мультивыделение: {ctl3.model.selection}'
# Ctrl+клик снимает врезку и возвращает её обратно
click(canvas3, *empty_point_of(zoom3), key='control')
assert ctl3.model.selection == [oid_text], ctl3.model.selection
click(canvas3, *empty_point_of(zoom3), key='control')
assert set(ctl3.model.selection) == {oid_text, oid_zoom3}

# --- 7a) групповой перенос: одинаковые пиксельные дельты ------------------
b0 = bounds(zoom3)
pos0 = pos_px(text3)
tc = center_of_rect(bbox_of(text3))
drag(canvas3, tc[0], tc[1], 30, 20)
b1 = bounds(zoom3)
pos1 = pos_px(text3)
dx_inset = (b1[0] - b0[0]) * axes_scale(ax3)[0]
dy_inset = (b1[1] - b0[1]) * axes_scale(ax3)[1]
close((dx_inset, dy_inset), (30.0, 20.0), tol=0.5,
      what='врезка уехала не на ту же дельту')
close((pos1[0] - pos0[0], pos1[1] - pos0[1]), (30.0, 20.0), tol=0.5,
      what='подпись уехала не на ту же дельту')
print('ok 7a: групповой перенос «врезка + подпись» на одну дельту')

# --- 7b) групповой ресайз: один коэффициент, undo одним шагом -------------
hist = pycasso._editor_history
n_before = len(hist.undo_stack)
r = rect_px(zoom3)
start = handle_point('se', r)
b = ctl3.model.group_bbox(ctl3.model.selection)
anchor = ctl3.model._corners(b)['nw']
f_target = 1.5
target = (anchor[0] + (start[0] - anchor[0]) * f_target,
          anchor[1] + (start[1] - anchor[1]) * f_target)
fs_before = text3.get_fontsize()
b_before = bounds(zoom3)
send(canvas3, 'button_press_event', *start)
send(canvas3, 'motion_notify_event', *target)
send(canvas3, 'button_release_event', *target)
assert len(hist.undo_stack) == n_before + 1, \
    f'групповой ресайз записан не одним действием: {len(hist.undo_stack)}'
b_after = bounds(zoom3)
close((b_after[2] / b_before[2], b_after[3] / b_before[3]),
      (f_target, f_target), tol=0.02,
      what='прямоугольник врезки масштабирован не общим коэффициентом')
close((text3.get_fontsize() / fs_before,), (f_target,), tol=0.05,
      what='fontsize подписи масштабирован не тем же коэффициентом')
assert hist.undo(), 'undo не сработал'
close(bounds(zoom3), b_before, tol=1e-12,
      what='undo не вернул прямоугольник врезки')
close((text3.get_fontsize(),), (fs_before,), tol=1e-12,
      what='undo не вернул fontsize подписи')
assert len(hist.undo_stack) == n_before, 'undo не снял шаг'
print('ok 7b: групповой ресайз — один коэффициент, undo одним шагом')

# --- 8) закрытие: выделение снято, рамок нет, повторный запуск не дублирует
n_press = len(canvas3.callbacks.callbacks.get('button_press_event', {}))
fig3._pycasso_close_save = False   # отмена: json не пишется
send(canvas3, 'close_event')
assert ctl3.model.selection == [], 'выделение не снято при закрытии'
assert not [p for p in fig3.artists if getattr(p, '_pycasso_frame', False)], \
    'рамки остались после закрытия'
# Контроллер и _Draggable добавляют по одному обработчику press; служебные
# подписки самого canvas (pan/zoom/pick) остаются.
assert len(canvas3.callbacks.callbacks.get('button_press_event', {})) \
    == n_press - 2, \
    ('подписки контроллера/_Draggable не сняты при закрытии: %d' % len(
        canvas3.callbacks.callbacks.get('button_press_event', {})))
pycasso._enable_drag_and_save()
ctl3b = getattr(fig3, '_pycasso_selection')
assert ctl3b is not ctl3, 'повторный interactive() не создал новый контроллер'
assert len(canvas3.callbacks.callbacks.get('button_press_event', {})) \
    == n_press, 'повторный запуск задвоил canvas-подписки'
assert ctl3b.model.selection == [], 'новый контроллер унаследовал выделение'
fig3._pycasso_close_save = False
send(canvas3, 'close_event')
plt.close(fig3)
print('ok 8: закрытие снимает выделение/рамки, повторный запуск не дублирует '
      'подписки')

# ===========================================================================
# Сцена 2: aspect='equal' — рамка/маркеры по заданному прямоугольнику.
# ===========================================================================
pycasso.init('t26eq')
fig4 = plt.figure(figsize=(6, 4), dpi=100)
ax4 = fig4.add_subplot(111)
pycasso.inset_axes([0.2, 0.2, 0.4, 0.4], ax=ax4, name='eq').set_aspect('equal')
eq = pycasso._state['insets'][0]
eq.plot([0, 1], [0, 1])
fig4.canvas.draw()
pycasso._enable_drag_and_save()
canvas4 = fig4.canvas
canvas4.draw()
ctl4 = getattr(fig4, '_pycasso_selection')
oid_eq = None
for oid, axins in ctl4.insets.items():
    if axins is eq:
        oid_eq = oid
r_eq = rect_px(eq)
# видимая область осей при aspect='equal' меньше заданного прямоугольника
vis = eq.get_window_extent(canvas4.get_renderer())
assert vis.width < r_eq[2] - 0.5 or vis.height < r_eq[3] - 0.5, \
    'aspect=equal не ужал видимую область — сцена теста неверна'
# клик в полосе заданного прямоугольника вне видимой области всё равно
# выделяет врезку: попадание — по заданному прямоугольнику
px = r_eq[0] + r_eq[2] * 0.97
py = r_eq[1] + r_eq[3] * 0.97
click(canvas4, px, py)
assert ctl4.model.selection == [oid_eq], \
    f'клик по заданному прямоугольнику не выделил врезку: {ctl4.model.selection}'
fr_eq = ctl4.frames[oid_eq]
close(fr_eq['rect'].get_bbox().bounds,
      (r_eq[0] - PAD, r_eq[1] - PAD, r_eq[2] + 2 * PAD, r_eq[3] + 2 * PAD),
      tol=0.5, what='рамка при aspect=equal не по заданному прямоугольнику')
for name, hp in fr_eq['handles'].items():
    close((hp.get_bbox().bounds[0] + hp.get_width() / 2,
           hp.get_bbox().bounds[1] + hp.get_height() / 2),
          handle_point(name, r_eq), tol=0.5,
          what='маркер при aspect=equal не в углу заданного прямоугольника')
# ресайз и сохранение точные
hp = handle_point('se', r_eq)
drag(canvas4, hp[0], hp[1], 20, 15)
b_eq = bounds(eq)
fig4._pycasso_close_save = True
send(canvas4, 'close_event')
pycasso.init('t26eq')
fig5 = plt.figure(figsize=(6, 4), dpi=100)
ax5 = fig5.add_subplot(111)
eq2 = pycasso.inset_axes([0.2, 0.2, 0.4, 0.4], ax=ax5, name='eq')
eq2.set_aspect('equal')
close(eq2._pycasso_bounds, b_eq, tol=1e-9,
      what='aspect=equal: прямоугольник после перезапуска')
plt.close(fig5)
print("ok 9: aspect='equal' — рамка/маркеры/попадание/сохранение по "
      'заданному прямоугольнику')

# ===========================================================================
# Сцена 3: врезка за пределами осей/фигуры, savefig (обычный и tight).
# ===========================================================================
pycasso.init('t26ob')
fig6 = plt.figure(figsize=(6, 4), dpi=100)
ax6 = fig6.add_subplot(111)
ax6.set_xlim(0, 6)
ax6.set_ylim(0, 4)
ob = pycasso.inset_axes([0.60, 0.60, 0.25, 0.25], ax=ax6, name='ob')
ob.plot([0, 1], [1, 0])
fig6.canvas.draw()
pycasso._enable_drag_and_save()
canvas6 = fig6.canvas
canvas6.draw()
ctl6 = getattr(fig6, '_pycasso_selection')
oid_ob = None
for oid, axins in ctl6.insets.items():
    if axins is ob:
        oid_ob = oid
# выделяем и тянем угол далеко вправо-вверх: врезка выходит за фигуру
click(canvas6, *empty_point_of(ob))
r_ob = rect_px(ob)
hp = handle_point('se', r_ob)
drag(canvas6, hp[0], hp[1], 400, 250)
b_ob = bounds(ob)
assert b_ob[0] + b_ob[2] > 0.9 and b_ob[1] + b_ob[3] > 0.9, \
    f'врезка не вышла за пределы осей: {b_ob}'
fig6._pycasso_close_save = True
send(canvas6, 'close_event')
# обычный savefig: холст ровно figsize*dpi, врезка обрезается канвасом
fig6.savefig('t26ob.png')
img = plt.imread('t26ob.png')
W, H = fig6.canvas.get_width_height()
assert img.shape[1] == W and img.shape[0] == H, \
    f'обычный savefig изменил холст: {img.shape} != {(H, W)}'
fig6.savefig('t26obtight.png', bbox_inches='tight')
img_tight = plt.imread('t26obtight.png')
assert img_tight.shape[1] > W or img_tight.shape[0] > H, \
    f"bbox_inches='tight' не расширил холст: {img_tight.shape} vs {(H, W)}"
# восстановление без ограничений
pycasso.init('t26ob')
fig7 = plt.figure(figsize=(6, 4), dpi=100)
ax7 = fig7.add_subplot(111)
ob2 = pycasso.inset_axes([0.60, 0.60, 0.25, 0.25], ax=ax7, name='ob')
close(ob2._pycasso_bounds, b_ob, tol=1e-9,
      what='врезка за границами не восстановилась')
plt.close(fig7)
print('ok 10: врезка за пределами осей/фигуры сохраняется и '
      "восстанавливается; savefig обрезает, tight расширяет")

for _f in ('t26.json', 't26m.json', 't26eq.json', 't26ob.json',
           't26.png', 't26ob.png', 't26obtight.png'):
    if os.path.exists(_f):
        os.remove(_f)
print('TEST26 OK: ресайз врезки маркерами, Shift, минимум 0.05, '
      'мультивыделение, size_scale и особые случаи работают')
