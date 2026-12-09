"""Тест 17: история действий и undo/redo (тикет 01 keyboard-history).

Без окон (синтетика mpl-событий через canvas.callbacks.process, как в
test_selection_resize.py): снимки «до/после» снимаются на уровне
_Draggable и _SelectionController, поэтому проверяются на Agg; undo/redo
вызываются напрямую у компонента истории pycasso._editor_history.
Тикет: .scratch/keyboard-history/issues/01-undo-redo-bare-editor.md:

- Ctrl+Z после drag текста возвращает позицию ДО drag точно (машинный
  эпсилон, координаты вызова); повторный Ctrl+Z отменяет предшествующее;
- Ctrl+Y возвращает отменённое; действие поверх отменённых отрезает
  «вперёд»;
- отмена масштабирования возвращает fontsize = base × коэффициент;
  отмена drag кончика — ann.xy; мультивыделение откатывается одним
  действием;
- промежуточные motion внутри одного drag не дробят действие;
- пустая история: undo/redo без исключений.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.exists('t17.json'):
    os.remove('t17.json')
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


pycasso.init('t17')
fig = plt.figure('t17', figsize=(6, 4), dpi=100)
ax = plt.subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)

a = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)
b = pycasso.text(4.0, 3.0, 'текст B', fontsize=10)
c = pycasso.annotate('стрелка', xy=(5.0, 2.0), xytext=(4.0, 1.0),
                     arrowprops=dict(arrowstyle='->'))

pycasso._enable_drag_and_save()
canvas = fig.canvas
canvas.draw()

hist = pycasso._editor_history
ctl = getattr(fig, '_pycasso_selection', None)
assert ctl is not None, 'контроллер выделения не создан'


def bbox_px(art):
    canvas.draw()
    bb = art.get_window_extent(canvas.get_renderer())
    return (bb.x0, bb.y0, bb.width, bb.height)


def center_px(bb):
    return (bb[0] + bb[2] / 2, bb[1] + bb[3] / 2)


def pos_px(art):
    canvas.draw()
    return tuple(float(v) for v in art.get_transform().transform(art.get_position()))


PAD = 6.0


def pad_corner(corner, bb):
    x, y, w, h = bb
    cx = x - PAD if 'w' in corner else x + w + PAD
    cy = y - PAD if 'n' in corner else y + h + PAD
    return (cx, cy)


def deselect():
    send(canvas, 'button_press_event', 400, 50)
    send(canvas, 'button_release_event', 400, 50)


def drag_text(art, dx=30, dy=20):
    """Одиночный drag обычным _Draggable: press/motion/release по центру."""
    cx, cy = center_px(bbox_px(art))
    p0 = art.get_position()
    send(canvas, 'button_press_event', cx, cy)
    send(canvas, 'motion_notify_event', cx + dx, cy + dy)
    send(canvas, 'button_release_event', cx + dx, cy + dy)
    return p0


# --- 0) пустая история: undo/redo без исключений -------------------------
assert hist.undo() is False and hist.redo() is False, 'пустая история шумит'

# --- 1) drag текста: undo возвращает позицию ДО drag точно ---------------
p_a0 = a.get_position()
drag_text(a)
p_a1 = a.get_position()
assert p_a1 != p_a0, 'drag не сместил текст'
assert len(hist.undo_stack) == 1, 'drag не попал в историю'
assert hist.undo() is True
assert a.get_position() == p_a0, \
    f'undo вернул неточную позицию: {a.get_position()} != {p_a0}'
assert hist.redo() is True
assert a.get_position() == p_a1, 'redo не вернул перемещение'
# повторный undo — вторая позиция в стеке, redo отрезан новым действием ниже

# --- 2) промежуточные motion не дробят действие ---------------------------
hist.reset()
cx, cy = center_px(bbox_px(a))
send(canvas, 'button_press_event', cx, cy)
send(canvas, 'motion_notify_event', cx + 5, cy + 3)
send(canvas, 'motion_notify_event', cx + 12, cy + 8)
send(canvas, 'motion_notify_event', cx + 30, cy + 20)
send(canvas, 'button_release_event', cx + 30, cy + 20)
assert len(hist.undo_stack) == 1, \
    f'drag с промежуточными motion дробится: {len(hist.undo_stack)}'

# --- 3) два действия: undo undo; redo; новое действие отрезает «вперёд» ---
hist.reset()
p_b0 = b.get_position()
drag_text(a)
p_b_moved = drag_text(b)
assert len(hist.undo_stack) == 2
assert hist.undo() and hist.undo()
assert b.get_position() == p_b0 and a.get_position() != p_a0
assert hist.redo()
assert b.get_position() == p_b_moved
assert hist.undo()  # снова отменили b
# новое действие поверх отменённого — «вперёд» отрезано
drag_text(b)
assert hist.redo() is False, 'redo доступен после нового действия'

# --- 4) отмена масштабирования: fontsize = base × коэффициент ------------
hist.reset()
deselect()
send(canvas, 'button_press_event', *center_px(bbox_px(a)))
send(canvas, 'button_release_event', *center_px(bbox_px(a)))
bb_a = bbox_px(a)
se = pad_corner('se', bb_a)
anchor = (bb_a[0], bb_a[1])
fs0, sc0 = a.get_fontsize(), getattr(a, '_pycasso_scale', 1.0)
pos_before_scale = a.get_position()
send(canvas, 'button_press_event', *se)
send(canvas, 'motion_notify_event',
     anchor[0] + (se[0] - anchor[0]) * 2.0, anchor[1] + (se[1] - anchor[1]) * 2.0)
send(canvas, 'button_release_event',
     anchor[0] + (se[0] - anchor[0]) * 2.0, anchor[1] + (se[1] - anchor[1]) * 2.0)
assert a.get_fontsize() != fs0, 'масштабирование не применилось'
assert len(hist.undo_stack) == 1
assert hist.undo()
assert a.get_fontsize() == fs0, \
    f'fontsize не восстановлен: {a.get_fontsize()} != {fs0}'
assert getattr(a, '_pycasso_scale', 1.0) == sc0
assert a.get_position() == pos_before_scale, \
    'undo масштабирования сместил позицию'
assert hist.redo()
assert abs(a.get_fontsize() - fs0 * 2.0) < 1.5

# --- 5) отмена drag кончика стрелки: ann.xy --------------------------------
hist.reset()
canvas.draw()
# позиция кончика в пикселях: приватный API с фолбэком (правило §7.11 —
# на старых mpl сигнатура без renderer)
try:
    tip_px = tuple(float(v) for v in c._get_position_xy(canvas.get_renderer()))
except TypeError:
    tip_px = tuple(float(v) for v in ax.transData.transform(c.xy))
tip0 = tuple(float(v) for v in c.xy)  # xy — в xycoords (data)
send(canvas, 'button_press_event', *tip_px)
send(canvas, 'motion_notify_event', tip_px[0] + 40, tip_px[1] + 30)
send(canvas, 'button_release_event', tip_px[0] + 40, tip_px[1] + 30)
assert tuple(float(v) for v in c.xy) != tip0, 'кончик не сместился'
assert c._pycasso_tip_pinned, 'кончик не закрепился'
assert len(hist.undo_stack) == 1
assert hist.undo()
assert tuple(float(v) for v in c.xy) == tip0, \
    f'undo не вернул xy: {tuple(c.xy)} != {tip0}'
assert not c._pycasso_tip_pinned, 'undo не снял закрепление кончика'
assert hist.redo()
assert tuple(float(v) for v in c.xy) != tip0
assert c._pycasso_tip_pinned

# --- 6) мультивыделение откатывается одним действием ----------------------
hist.reset()
deselect()
ca, cb = center_px(bbox_px(a)), center_px(bbox_px(b))
send(canvas, 'button_press_event', *ca, key='control')
send(canvas, 'button_release_event', *ca, key='control')
send(canvas, 'button_press_event', *cb, key='control')
send(canvas, 'button_release_event', *cb, key='control')
pa, pb = a.get_position(), b.get_position()
# тянем группу за выделенный B
send(canvas, 'button_press_event', *cb)
send(canvas, 'motion_notify_event', cb[0] + 30, cb[1] + 20)
send(canvas, 'button_release_event', cb[0] + 30, cb[1] + 20)
assert a.get_position() != pa and b.get_position() != pb, 'группа не поехала'
assert len(hist.undo_stack) == 1, \
    f'групповое перемещение записано не одним действием: {len(hist.undo_stack)}'
assert hist.undo()
assert a.get_position() == pa and b.get_position() == pb, \
    'undo мультивыделения не вернул оба объекта'

# --- 7) клик без движения — не действие ------------------------------------
hist.reset()
n0 = len(hist.undo_stack)
cx, cy = center_px(bbox_px(a))
send(canvas, 'button_press_event', cx, cy)
send(canvas, 'button_release_event', cx, cy)
assert len(hist.undo_stack) == 0, 'клик без движения попал в историю'

# --- 8) после undo сохранение в json учитывает текущее состояние ----------
# Тикет 04: закрытие без метки = отмена; имитируем Enter (сохранение).
fig._pycasso_close_save = True
send(canvas, 'close_event')
raw = json.load(open('t17.json', encoding='utf-8'))['texts']
# undo группового перемещения учтён: смещение в json равно фактическому
# положению артиста (после undo группы A стоит на позиции до drag'а)
pa_final = a.get_position()
off_a = raw['текст A']['offset']
assert abs(off_a[0] - (pa_final[0] - 1.0)) < 1e-9 and \
       abs(off_a[1] - (pa_final[1] - 1.0)) < 1e-9, \
    f'json разошёлся с undo-состоянием: {off_a} vs {pa_final}'
pb_final = b.get_position()
off_b = raw['текст B']['offset']
assert abs(off_b[0] - (pb_final[0] - 4.0)) < 1e-9 and \
       abs(off_b[1] - (pb_final[1] - 3.0)) < 1e-9, \
    f'json разошёлся с undo-состоянием B: {off_b} vs {pb_final}'

os.remove('t17.json')
print('TEST17 OK: undo/redo работают (позиция, кончик, размер, мультивыделение)')
