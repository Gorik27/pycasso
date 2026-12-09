"""Тест 15: выделение рамкой, мультивыделение, пропорциональный размер.

Без окон (синтетика mpl-событий через canvas.callbacks.process, как в
test_arrow_tip.py): контроллер выделения работает на canvas-событиях,
поэтому проверяется на Agg. Покрывает тикет
.scratch/selection-resize/issues/01-selection-frames-and-resize.md:

- активация рамки первым кликом; перенос выделения; сброс по пустому
  месту; Ctrl-переключение; персональные рамки у каждого выделенного;
- совместное перемещение при мультивыделении; клик без движения не
  смещает;
- пропорциональность масштабирования; групповой масштаб одним
  коэффициентом с неподвижным противоположным углом каждого объекта;
  неизменность якорной позиции при групповом растяжении; минимальный
  размер и запрет переворота;
- рамки — временные artists: после close_event в фигуре их нет.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.exists('t15.json'):
    os.remove('t15.json')
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import CloseEvent, MouseEvent
import pycasso


def send(canvas, name, x=None, y=None, button=1, key=None):
    if x is None:
        ev = CloseEvent(name, canvas)
    else:
        ev = MouseEvent(name, canvas, x, y, button=button, key=key)
    canvas.callbacks.process(name, ev)


pycasso.init('t15')
fig = plt.figure('t15', figsize=(6, 4), dpi=100)
ax = plt.subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)

a = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)
b = pycasso.text(4.0, 3.0, 'текст B', fontsize=10)

pycasso._enable_drag_and_save()
canvas = fig.canvas
canvas.draw()

ctl = getattr(fig, '_pycasso_selection', None)
assert ctl is not None, 'контроллер выделения не создан _enable_drag_and_save'


def bbox_px(art):
    canvas.draw()
    bb = art.get_window_extent(canvas.get_renderer())
    return (bb.x0, bb.y0, bb.width, bb.height)


def center_px(bb):
    return (bb[0] + bb[2] / 2, bb[1] + bb[3] / 2)


def pos_px(art):
    canvas.draw()
    return tuple(float(v) for v in art.get_transform().transform(art.get_position()))


def visible_frames():
    return sorted(oid for oid, fr in ctl.frames.items()
                  if fr['rect'].get_visible())


def fs(art):
    return art.get_fontsize()


PAD = 6.0  # выступ рамки за bbox (pycasso _SEL_PAD)


def pad_corner(corner, bb):
    """Угол РАМКИ (bbox + PAD) — там нарисован квадратный маркер."""
    x, y, w, h = bb
    cx = x - PAD if 'w' in corner else x + w + PAD
    cy = y - PAD if 'n' in corner else y + h + PAD
    return (cx, cy)


def deselect():
    send(canvas, 'button_press_event', 400, 50)
    send(canvas, 'button_release_event', 400, 50)


# --- 1) первый клик показывает рамку; клик по другому переносит; пустое
#        место снимает -------------------------------------------------
ba = bbox_px(a)
ca = center_px(ba)
send(canvas, 'button_press_event', *ca)
send(canvas, 'button_release_event', *ca)
assert ctl.model.selection == [0], f'рамка не активирована: {ctl.model.selection}'
assert visible_frames() == [0], f'рамка не видна: {visible_frames()}'

cb = center_px(bbox_px(b))
send(canvas, 'button_press_event', *cb)
send(canvas, 'button_release_event', *cb)
assert ctl.model.selection == [1], f'выделение не перенеслось: {ctl.model.selection}'
assert visible_frames() == [1]

deselect()
assert ctl.model.selection == [], 'клик по пустому месту не снял выделение'
assert visible_frames() == [], 'рамки не исчезли при сбросе'

# --- 2) Ctrl-переключение; персональная рамка у каждого ----------------
send(canvas, 'button_press_event', *ca)
send(canvas, 'button_release_event', *ca)
send(canvas, 'button_press_event', *cb, key='control')
send(canvas, 'button_release_event', *cb, key='control')
assert ctl.model.selection == [0, 1], f'Ctrl+клик не добавил: {ctl.model.selection}'
assert visible_frames() == [0, 1], 'у каждого выделенного должна быть своя рамка'
send(canvas, 'button_press_event', *ca, key='control')
send(canvas, 'button_release_event', *ca, key='control')
assert ctl.model.selection == [1], f'Ctrl+клик не убрал: {ctl.model.selection}'

# --- 3) совместное перемещение при мультивыделении ----------------------
# после шага 2 выделен только B ([1]); Ctrl+клик по A добавляет его
send(canvas, 'button_press_event', *ca, key='control')
send(canvas, 'button_release_event', *ca, key='control')
assert ctl.model.selection == [1, 0], f'мультивыделение собрано неверно: {ctl.model.selection}'

pos_a0, pos_b0 = pos_px(a), pos_px(b)
# тянем группу за УЖЕ ВЫДЕЛЕННЫЙ объект (центр B): обычный клик по
# невыделенному заменил бы выделение одиночным (так задумано в модели)
send(canvas, 'button_press_event', *cb)
send(canvas, 'motion_notify_event', cb[0] + 30, cb[1] + 20)   # > 3 px
send(canvas, 'button_release_event', cb[0] + 30, cb[1] + 20)
pos_a1, pos_b1 = pos_px(a), pos_px(b)
da = (pos_a1[0] - pos_a0[0], pos_a1[1] - pos_a0[1])
db = (pos_b1[0] - pos_b0[0], pos_b1[1] - pos_b0[1])
assert abs(da[0]) > 1 and abs(da[1]) > 1, f'A не сдвинулся: {da}'
assert abs(da[0] - db[0]) < 1e-6 and abs(da[1] - db[1]) < 1e-6, \
    f'смещения разные: {da} != {db}'

# --- 4) клик по выделенному без движения не смещает ---------------------
pos_a2 = pos_px(a)
send(canvas, 'button_press_event', cb[0] + 30, cb[1] + 20)
send(canvas, 'button_release_event', cb[0] + 30, cb[1] + 20)
assert pos_px(a) == pos_a2, 'клик без движения сместил объект'

# --- 5) одиночное пропорциональное растягивание за угол -----------------
deselect()
send(canvas, 'button_press_event', ca[0] + 30, ca[1] + 20)   # выделить A
send(canvas, 'button_release_event', ca[0] + 30, ca[1] + 20)
bb_a = bbox_px(a)
# в display-пикселях y растёт вверх: угол 'se' модели — правый НИЖНИЙ,
# противоположный (неподвижный) — левый ВЕРХНИЙ
se = pad_corner('se', bb_a)
# display-координаты: y растёт вверх, поэтому model-'se' — визуально
# правый-ВЕРХНИЙ, противоположный (неподвижный) — левый-НИЖНИЙ (x0, y0)
anchor_fixed = (bb_a[0], bb_a[1])
f_target = 2.0
target = (anchor_fixed[0] + (se[0] - anchor_fixed[0]) * f_target,
          anchor_fixed[1] + (se[1] - anchor_fixed[1]) * f_target)
fs0 = fs(a)
send(canvas, 'button_press_event', *se)
send(canvas, 'motion_notify_event', *target)
send(canvas, 'button_release_event', *target)
bb_a2 = bbox_px(a)
ratio_w = bb_a2[2] / bb_a[2]
ratio_h = bb_a2[3] / bb_a[3]
assert abs(ratio_w - ratio_h) < 0.05, f'растяжение непропорционально: {ratio_w} vs {ratio_h}'
assert abs(ratio_w - f_target) < 0.15, f'коэффициент не тот: {ratio_w}'
assert abs(fs(a) / fs0 - f_target) < 0.15, f'fontsize не масштабировался: {fs0} -> {fs(a)}'
anchor_after = (bb_a2[0], bb_a2[1])
assert abs(anchor_after[0] - anchor_fixed[0]) < 1.5 and \
       abs(anchor_after[1] - anchor_fixed[1]) < 1.5, \
    f'неподвижный угол поплыл: {anchor_fixed} -> {anchor_after}'

# --- 6) групповой масштаб одним коэффициентом, каждый на месте ----------
deselect()
send(canvas, 'button_press_event', *center_px(bbox_px(a)), key='control')
send(canvas, 'button_release_event', *center_px(bbox_px(a)), key='control')
bb_b3 = bbox_px(b)
cb3 = center_px(bb_b3)
send(canvas, 'button_press_event', *cb3, key='control')
send(canvas, 'button_release_event', *cb3, key='control')
assert set(ctl.model.selection) == {0, 1}, f'мультивыделение потерялось: {ctl.model.selection}'

bb_a3 = bbox_px(a)
anchor_a = (bb_a3[0], bb_a3[1])     # model-nw: левый-нижний угол A
anchor_b = (bb_b3[0], bb_b3[1])     # и угол B
fsa, fsb = fs(a), fs(b)
corner = pad_corner('se', bb_b3)               # тянем за se-угол рамки B
f_target = 1.5
# коэффициент считается от ОБЩЕЙ рамки группы: противоположный угол
# (min x, min y) по обоим объектам
g_anchor = (min(bb_a3[0], bb_b3[0]), min(bb_a3[1], bb_b3[1]))
target = (g_anchor[0] + (corner[0] - g_anchor[0]) * f_target,
          g_anchor[1] + (corner[1] - g_anchor[1]) * f_target)
send(canvas, 'button_press_event', *corner)
send(canvas, 'motion_notify_event', *target)
send(canvas, 'button_release_event', *target)
bb_a4 = bbox_px(a)
bb_b4 = bbox_px(b)
ra = bb_a4[2] / bb_a3[2]
rb = bb_b4[2] / bb_b3[2]
assert abs(ra - rb) < 0.05, f'коэффициенты у объектов разные: {ra} vs {rb}'
assert abs(ra - f_target) < 0.15, f'общий коэффициент не тот: {ra}'
assert abs(fs(a) / fsa - fs(b) / fsb) < 0.05, 'fontsize масштабировался разными коэффициентами'
anchor_a4 = (bb_a4[0], bb_a4[1])
anchor_b4 = (bb_b4[0], bb_b4[1])
assert abs(anchor_a4[0] - anchor_a[0]) < 1.5 and abs(anchor_a4[1] - anchor_a[1]) < 1.5, \
    f'якорь A сместился: {anchor_a} -> {anchor_a4}'
assert abs(anchor_b4[0] - anchor_b[0]) < 1.5 and abs(anchor_b4[1] - anchor_b[1]) < 1.5, \
    f'якорь B сместился: {anchor_b} -> {anchor_b4}'

# --- 7) минимальный размер и запрет переворота ---------------------------
deselect()
bb_b5 = bbox_px(b)
cb5 = center_px(bb_b5)
send(canvas, 'button_press_event', *cb5)
send(canvas, 'button_release_event', *cb5)
se5 = pad_corner('se', bb_b5)
nw5 = (bb_b5[0], bb_b5[1] + bb_b5[3])
# тянем угол ДАЛЕКО за противоположный угол — сильное сжатие (и попытка
# «перевернуть»): f утоплен на MIN_SIZE, размеры не могут стать <= 0
send(canvas, 'button_press_event', *se5)
send(canvas, 'motion_notify_event', nw5[0] + 2, nw5[1] - 2)
send(canvas, 'button_release_event', nw5[0] + 2, nw5[1] - 2)
bb_b6 = bbox_px(b)
assert bb_b6[2] >= 18 - 1.0 and bb_b6[3] >= 18 - 1.0, \
    f'минимальный размер нарушен: {bb_b6[2]:.1f}x{bb_b6[3]:.1f}'

# --- 8) close_event: рамки — временные artists, в фигуре не остаются ----
# Тикет 04: закрытие без метки = отмена; имитируем Enter (сохранение).
fig._pycasso_close_save = True
send(canvas, 'close_event')
leftover = [p for p in fig.artists if getattr(p, '_pycasso_frame', False)]
assert not leftover, f'рамки остались в фигуре после закрытия: {leftover}'

# json: позиции после правок сохранены (смещения от координат вызова);
# оба объекта тянули за угол — у обоих появился и 'scale' (тикет 02)
raw = json.load(open('t15.json', encoding='utf-8'))['texts']
assert set(raw['текст A']) == {'offset', 'scale'} and \
    set(raw['текст B']) == {'offset', 'scale'}, raw

os.remove('t15.json')
print('TEST15 OK: выделение рамкой, мультивыделение и пропорциональный размер работают')
