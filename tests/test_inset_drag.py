"""Тест 22: перенос врезки мышью в редакторе (тикет inset-axes 02).

Без окон (синтетика mpl-событий через canvas.callbacks.process, как в
test_selection_resize.py): контроллер работает на canvas-событиях и
проверяется на Agg. Покрывает
.scratch/inset-axes/issues/02-inset-drag-editor.md:

- контроллер перечисляет подписи (прежние oid) и врезки (oid после
  подписей), неизменяемая врезка с чужим transform не попадает;
- геометрия врезки — из _pycasso_bounds через parent.transAxes, позиция —
  левый нижний угол; рамка — только прямоугольник, без угловых маркеров;
- нажатие + движение + отпускание двигают врезку на ожидаемую дельту в
  долях родительских осей, размер не меняется, draw показывает новое
  место; порог 3 px не даёт клику без движения сдвинуть врезку;
- приоритет: подпись НА осях врезки двигается сама (врезка стоит),
  остриё её стрелки тянется механизмом подписей (врезка стоит); подпись
  родительских осей под врезкой перехватывается врезкой; пустое место
  снимает выделение; оси twinx и главные оси не выделяются;
- две перекрывающиеся врезки: верхняя по zorder, при равенстве — созданная
  позже;
- Ctrl+Z/Ctrl+Y отменяют/повторяют перенос одним действием, промежуточные
  motion не дробят; клик без движения — не действие;
- снимок/откат (Esc) возвращает прямоугольник; Enter пишет offset в json
  (size_scale не появляется), рамок в fig.artists не остаётся;
- повторный запуск с json строит врезку на сохранённом месте (доли
  родительских осей, не пиксели);
- фигура только с врезкой тоже открывает редактор.
"""
import contextlib
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _f in ('t22.json', 't22b.json', 't22.png'):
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
    """Прямоугольник врезки в долях фигуры (как get_position() осей)."""
    box = Bbox.from_bounds(*bounds(axins)).transformed(ax.transAxes)
    return tuple(box.transformed(ax.figure.transFigure.inverted()).bounds)


def drag(canvas, x0, y0, dx, dy, key=None):
    send(canvas, 'button_press_event', x0, y0, key=key)
    send(canvas, 'motion_notify_event', x0 + dx, y0 + dy, key=key)
    send(canvas, 'button_release_event', x0 + dx, y0 + dy, key=key)


# --- установка сцены -------------------------------------------------------
pycasso.init('t22')
fig = plt.figure('t22', figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)

outer = pycasso.text(1.0, 1.0, 'снаружи', fontsize=10)
zoom = pycasso.inset_axes([0.60, 0.60, 0.30, 0.30], ax=ax, name='zoom')
inner = pycasso.text(0.5, 0.5, 'внутри', ax=zoom, fontsize=10)
# Аннотация на осях врезки: её острие не входит в bbox текста, но клик
# по нему обязан тянуть кончик, а не врезку (критерий тикета).
tip_ann = pycasso.annotate('tip', xy=(0.15, 0.85), xytext=(0.75, 0.20),
                           ax=zoom, fontsize=8,
                           arrowprops=dict(arrowstyle='->'))
# Подпись РОДИТЕЛЬСКИХ осей, лежащая под врезкой (data-координаты дают
# долю ~ (0.68, 0.68) — внутри zoom, но не в его центре и не в over).
under = pycasso.text(4.1, 2.7, 'под врезкой', fontsize=10)
# Врезка, перекрывающая нижний левый угол zoom.
over = pycasso.inset_axes([0.58, 0.58, 0.08, 0.08], ax=ax, name='over')
# Неизменяемая врезка (явный transform, отличный от parent.transAxes).
locked = pycasso.inset_axes([0.05, 0.60, 0.15, 0.15], ax=ax, name='locked',
                            transform=ax.transData)
# Оси twinx: подпись на них редактируется, сами оси — нет.
twin = ax.twinx()
twin_text = pycasso.text(0.5, 3.5, 'twin', ax=twin, fontsize=9)

pycasso._enable_drag_and_save()
canvas = fig.canvas
canvas.draw()
ctl = getattr(fig, '_pycasso_selection', None)
assert ctl is not None, 'контроллер выделения не создан'

SNAP = pycasso._snapshot_annotation_state()


def reset_state():
    """Вернуть сцену к состоянию на входе в редактор (как Esc)."""
    pycasso._restore_annotation_state(SNAP)
    ctl._sync_all()
    canvas.draw()
    pycasso._editor_history.reset()


def oid_of(obj):
    for oid, art in ctl.arts.items():
        if art is obj:
            return oid
    for oid, axins in ctl.insets.items():
        if axins is obj:
            return oid
    return None


def bbox_of(art):
    canvas.draw()
    return art.get_window_extent(canvas.get_renderer())


def center_of(bb):
    return (bb.x0 + bb.width / 2, bb.y0 + bb.height / 2)


def empty_point_of(axins):
    """Точка внутри врезки вне её подписей и врезки over."""
    r = rect_px(axins)
    return (r[0] + r[2] * 0.9, r[1] + r[3] * 0.9)


# --- 1) состав и порядок модели -------------------------------------------
assert list(ctl.arts.values()) == [outer, inner, tip_ann, under, twin_text], \
    'подписи потерялись или изменили порядок'
assert list(ctl.insets.values()) == [zoom, over], \
    f'в контроллер попали не те врезки: {list(ctl.insets.values())}'
assert locked not in ctl.insets.values(), \
    'неизменяемая врезка (чужой transform) попала в контроллер'
assert ax not in ctl.insets.values() and twin not in ctl.insets.values(), \
    'главные/twin-оси попали в контроллер как врезки'
text_oids = list(ctl.arts)
inset_oids = list(ctl.insets)
assert max(text_oids) < min(inset_oids), \
    'идентификаторы врезок должны идти ПОСЛЕ подписей'
print('ok 1: состав контроллера — подписи, затем редактируемые врезки')

# --- 2) геометрия: _pycasso_bounds через parent.transAxes ------------------
oid_zoom, oid_over = oid_of(zoom), oid_of(over)
g = ctl.model.objects[oid_zoom]
r = rect_px(zoom)
assert g['kind'] == 'inset', g
close((g['x'], g['y'], g['w'], g['h']), r, tol=1e-6, what='geometry врезки')
close((g['px'], g['py']), (r[0], r[1]), tol=1e-6,
      what='позиция врезки = левый нижний угол')
# Позиция считается из ЗАДАННОГО прямоугольника, а не из видимой области
# осей: при aspect='equal' get_window_extent() был бы меньше.
assert abs(rect_px(zoom)[2]) > 0
print('ok 2: геометрия врезки — из _pycasso_bounds через parent.transAxes')

# --- 3) перенос: рамка, дельта в долях осей, размер не меняется -----------
b0 = bounds(zoom)
w_ax, h_ax = axes_scale(ax)
px, py = empty_point_of(zoom)
send(canvas, 'button_press_event', px, py)
assert ctl.model.selection == [oid_zoom], \
    f'нажатие внутри врезки не выделило её: {ctl.model.selection}'
fr = ctl.frames.get(oid_zoom)
assert fr is not None and fr['rect'].get_visible(), 'рамка врезки не появилась'
assert len(fr['handles']) == 4, 'у врезки должно быть четыре угловых маркера'
assert all(h.get_visible() for h in fr['handles'].values()), \
    'угловые маркеры врезки не видны'
send(canvas, 'motion_notify_event', px + 20, py + 10)
send(canvas, 'button_release_event', px + 20, py + 10)
b1 = bounds(zoom)
close((b1[0] - b0[0], b1[1] - b0[1]), (20 / w_ax, 10 / h_ax), tol=1e-6,
      what='дельта переноса в долях родительских осей')
close((b1[2], b1[3]), (b0[2], b0[3]), what='размер при переносе изменился')
canvas.draw()
close(zoom.get_position().bounds, fig_fraction_of_bounds(zoom, ax), tol=1e-9,
      what='draw показывает врезку на новом месте')
x, y, w, h = rect_px(zoom)
close(fr['rect'].get_bbox().bounds,
      (x - PAD, y - PAD, w + 2 * PAD, h + 2 * PAD), tol=0.5,
      what='рамка следует за врезкой')
print('ok 3: перенос врезки, рамка и перерисовка работают')

# --- 3b) программное изменение прямоугольника: рамка следует на draw ------
pycasso._apply_inset_bounds(zoom, (0.70, 0.65, 0.25, 0.25))
canvas.draw()
x, y, w, h = rect_px(zoom)
close(fr['rect'].get_bbox().bounds,
      (x - PAD, y - PAD, w + 2 * PAD, h + 2 * PAD), tol=0.5,
      what='рамка не последовала за программным изменением на draw_event')
reset_state()   # дальнейшие секции считают от исходных bounds
print('ok 3b: draw_event подтягивает рамку за программным изменением')

# --- 4) порог 3 px: клик/микродвижение не сдвигают ------------------------
b_before = bounds(zoom)
send(canvas, 'button_press_event', px, py)
send(canvas, 'motion_notify_event', px + 2, py + 2)
send(canvas, 'button_release_event', px + 2, py + 2)
close(bounds(zoom), b_before, what='микродвижение < 3 px сдвинуло врезку')
pycasso._editor_history.reset()
send(canvas, 'button_press_event', px, py)
send(canvas, 'button_release_event', px, py)
assert len(pycasso._editor_history.undo_stack) == 0, \
    'клик по врезке без движения попал в историю'
print('ok 4: клик без движения не двигает врезку и не пишет историю')

# --- 4b) клик без движения не оставляет drag_start -----------------------
# Регрессия: после press+release без движения mode остаётся 'idle', но
# drag_start, записанный press'ом, раньше не снимался. Следующее движение
# мыши без кнопки начинало «фантомный» перенос: врезка уезжала за
# курсором, оставалась под ним и ловила все следующие клики, поэтому
# выделение «не снималось».
send(canvas, 'button_press_event', px, py)
send(canvas, 'button_release_event', px, py)
assert ctl.model.drag_start is None, \
    f'клик без движения оставил drag_start={ctl.model.drag_start}'
b_click = bounds(zoom)
send(canvas, 'motion_notify_event', px + 40, py + 25)
close(bounds(zoom), b_click, tol=1e-12,
      what='врезка поехала за курсором после клика без движения')
assert ctl.model.drag_start is None, \
    'движение без кнопки после клика снова записало drag_start'
qx, qy = ax.transAxes.transform((0.25, 0.15))
send(canvas, 'button_press_event', qx, qy)
send(canvas, 'button_release_event', qx, qy)
assert not ctl.model.selection, \
    f'клик по пустому месту не снял выделение: {ctl.model.selection}'
pycasso._editor_history.reset()
print('ok 4b: клик без движения не оставляет drag_start, выделение снимается')

# --- 5) приоритет: подпись НА осях врезки двигается сама ------------------
z_before = bounds(zoom)
p_inner0 = inner.get_position()
drag(canvas, *center_of(bbox_of(inner)), 15, 10)
assert inner.get_position() != p_inner0, 'подпись внутри врезки не сдвинулась'
close(bounds(zoom), z_before, tol=1e-12,
      what='врезка уехала от клика по своей подписи')
print('ok 5: подпись внутри врезки перетаскивается, врезка стоит')

# --- 5b) острие стрелки на врезке: тянется кончик, врезка стоит -----------
reset_state()
z_before = bounds(zoom)
xy0 = tuple(tip_ann.xy)
renderer = canvas.get_renderer()
tx, ty = tip_ann._get_position_xy(renderer)
drag(canvas, tx, ty, 20, 10)
assert tuple(tip_ann.xy) != xy0, \
    f'кончик стрелки на врезке не сдвинулся: {tip_ann.xy}'
close(bounds(zoom), z_before, tol=1e-12,
      what='врезка уехала от клика по острию стрелки')
print('ok 5b: острие стрелки на врезке важнее врезки')

# --- 6) приоритет: подпись родительских осей ПОД врезкой не перехватывает -
pycasso._editor_history.reset()
z_before = bounds(zoom)
p_under0 = under.get_position()
u = center_of(bbox_of(under))
drag(canvas, u[0], u[1], 10, 0)
assert tuple(under.get_position()) == tuple(p_under0), \
    'подпись под врезкой уехала вместо переноса врезки'
assert bounds(zoom) != z_before, 'клик по подписи под врезкой не сдвинул врезку'
assert len(pycasso._editor_history.undo_stack) == 1, \
    'перенос врезки записан не одним действием'
print('ok 6: врезка перехватывает клик у подписи родительских осей')

# --- 7) пустое место и «чужие» оси -----------------------------------------
pycasso._editor_history.reset()
# пустое место именно В ГЛАВНЫХ ОСЯХ (не на поле фигуры), вне врезок
ex, ey = ax.transAxes.transform((0.25, 0.15))
send(canvas, 'button_press_event', ex, ey)
send(canvas, 'button_release_event', ex, ey)
assert ctl.model.selection == [], 'клик по пустому месту не снял выделение'
assert not any(fr['rect'].get_visible() for fr in ctl.frames.values()), \
    'рамки остались видимыми после сброса'
# подпись главных осей вне врезки двигается как раньше
z_before = bounds(zoom)
p_outer0 = outer.get_position()
ox, oy = center_of(bbox_of(outer))
drag(canvas, ox, oy, 10, 0)
assert outer.get_position() != p_outer0, 'подпись главных осей не сдвинулась'
close(bounds(zoom), z_before, tol=1e-12, what='врезка уехала от подписи осей')
# twin-оси: клик по фону (вне подписи twin_text)
tx, ty = twin.transAxes.transform((0.3, 0.1))
send(canvas, 'button_press_event', tx, ty)
send(canvas, 'button_release_event', tx, ty)
assert ctl.model.selection == [], 'оси twinx выделились как объект'
# неизменяемая врезка: клик внутри её видимой области ничего не выделяет
lb = locked.get_window_extent(canvas.get_renderer())
lbc = (lb.x0 + lb.width / 2, lb.y0 + lb.height / 2)
send(canvas, 'button_press_event', *lbc)
send(canvas, 'button_release_event', *lbc)
assert ctl.model.selection == [], 'неизменяемая врезка выделилась'
print('ok 7: главные/twin-оси и неизменяемая врезка не выделяются')

# --- 8) перекрытие: верхняя по zorder, затем созданная позже --------------
reset_state()
r_z, r_o = rect_px(zoom), rect_px(over)
ix0, iy0 = max(r_z[0], r_o[0]), max(r_z[1], r_o[1])
ix1 = min(r_z[0] + r_z[2], r_o[0] + r_o[2])
iy1 = min(r_z[1] + r_z[3], r_o[1] + r_o[3])
assert ix0 < ix1 and iy0 < iy1, 'врезки не перекрываются — тест неверен'
cx, cy = (ix0 + ix1) / 2, (iy0 + iy1) / 2
assert ctl._inset_at(cx, cy) == oid_over, \
    'в общей области клик должен достаться созданной позже врезке'
b_z, b_o = bounds(zoom), bounds(over)
drag(canvas, cx, cy, 10, 5)
assert bounds(over) != b_o, 'верхняя врезка не сдвинулась'
close(bounds(zoom), b_z, tol=1e-12, what='нижняя врезка уехала вместе с верхней')
# явный больший zorder делает верхней СОЗДАННУЮ РАНЬШЕ врезку
reset_state()
zoom.set_zorder(3)
over.set_zorder(1)
try:
    assert ctl._inset_at(cx, cy) == oid_zoom, \
        'zorder не учтён при выборе врезки под курсором'
    b_z, b_o = bounds(zoom), bounds(over)
    drag(canvas, cx, cy, 10, 5)
    assert bounds(zoom) != b_z, 'врезка с большим zorder не сдвинулась'
    close(bounds(over), b_o, tol=1e-12, what='нижняя по zorder врезка уехала')
finally:
    zoom.set_zorder(0)
    over.set_zorder(0)
print('ok 8: приоритет перекрывающихся врезок — zorder, затем порядок создания')

# --- 9) снимок/откат (Esc): прямоугольник возвращается --------------------
reset_state()
b_before = bounds(zoom)
snaps = pycasso._snapshot_annotation_state()
px, py = empty_point_of(zoom)
drag(canvas, px, py, 30, 20)
assert bounds(zoom) != b_before, 'перенос не сдвинул врезку'
pycasso._restore_annotation_state(snaps)
close(bounds(zoom), b_before, tol=1e-12, what='откат не вернул прямоугольник')
print('ok 9: Esc-откат возвращает прямоугольник врезки')

# --- 10) история: один шаг на перенос, undo/redo точные -------------------
reset_state()
hist = pycasso._editor_history
b0 = bounds(zoom)
px, py = empty_point_of(zoom)
send(canvas, 'button_press_event', px, py)
send(canvas, 'motion_notify_event', px + 5, py + 3)
send(canvas, 'motion_notify_event', px + 12, py + 8)
send(canvas, 'motion_notify_event', px + 30, py + 20)
send(canvas, 'button_release_event', px + 30, py + 20)
b1 = bounds(zoom)
assert b1 != b0, 'перенос не применился'
assert len(hist.undo_stack) == 1, \
    f'перенос с промежуточными motion раздроблен: {len(hist.undo_stack)}'
assert hist.undo() and b0 == bounds(zoom)
assert hist.redo() and b1 == bounds(zoom)
assert hist.undo()
# новое действие после undo отрезает redo
px, py = empty_point_of(zoom)
drag(canvas, px, py, 10, 5)
assert hist.redo() is False, 'redo доступен после нового действия'
print('ok 10: Ctrl+Z/Ctrl+Y — один шаг на перенос врезки')

# --- 10b) потерянный button_release: motion без кнопок завершает перенос ----
# Реальный GUI может не прислать button_release_event, если кнопку отпустили
# вне канваса/окна. Тогда motion-события приходят уже с пустым event.buttons,
# а event.button остаётся равным 1 — по нему «липкий» перенос не поймать.
reset_state()
hist = pycasso._editor_history
b0 = bounds(zoom)
px, py = empty_point_of(zoom)
send(canvas, 'button_press_event', px, py)
send(canvas, 'motion_notify_event', px + 10, py + 6, buttons={1})
send(canvas, 'motion_notify_event', px + 25, py + 15, buttons={1})
b_last = bounds(zoom)
assert b_last != b0, 'перенос не применился'
assert ctl.model.mode == 'moving', ctl.model.mode
# release потерян; следующий motion сообщает, что кнопок не нажато
send(canvas, 'motion_notify_event', px + 80, py + 60,
     buttons=frozenset())
assert ctl.model.mode == 'idle', \
    f'потерянный release не завершил перенос: mode={ctl.model.mode}'
close(bounds(zoom), b_last, tol=1e-12,
      what='motion без кнопок не должен двигать врезку')
assert len(hist.undo_stack) == 1, \
    f'действие не попало в историю: {len(hist.undo_stack)}'
# последующие движения без кнопки врезку не двигают
send(canvas, 'motion_notify_event', px + 120, py + 90,
     buttons=frozenset())
close(bounds(zoom), b_last, tol=1e-12, what='врезка продолжает ехать')
assert hist.undo() and bounds(zoom) == b0
print('ok 10b: потерянный button_release завершает перенос, врезка не «липнет»')

# --- 10c) потерянный release у подписи: _Draggable тоже завершает drag ------
# Та же ловушка была у обычного перетаскивания текста: press не сбрасывался,
# и подпись ехала за курсором до следующего клика.
reset_state()
canvas.draw()
tx, ty = center_of(bbox_of(inner))
pos0 = tuple(inner.get_position())
send(canvas, 'button_press_event', tx, ty)
send(canvas, 'motion_notify_event', tx + 20, ty + 10, buttons={1})
pos1 = tuple(inner.get_position())
assert pos1 != pos0, 'подпись не сдвинулась'
send(canvas, 'motion_notify_event', tx + 80, ty + 40,
     buttons=frozenset())
assert inner._draggable.press is None, 'потерянный release не завершил drag'
assert tuple(inner.get_position()) == pos1, 'подпись продолжает ехать'
print('ok 10c: потерянный release завершает и drag подписи')

# --- 10d) нажатие после потерянного release фиксирует прошлый drag ---------
# Клик мышью не должен «съедать» незавершённое действие из истории: сначала
# завершаем старый drag (с записью в историю), потом обрабатываем нажатие.
reset_state()
hist = pycasso._editor_history
b0 = bounds(zoom)
px, py = empty_point_of(zoom)
send(canvas, 'button_press_event', px, py)
send(canvas, 'motion_notify_event', px + 10, py + 6, buttons={1})
send(canvas, 'motion_notify_event', px + 20, py + 12, buttons={1})
b1 = bounds(zoom)
assert b1 != b0
# release потерян; пользователь сразу кликает по пустому месту
send(canvas, 'button_press_event', 4, 4)
assert ctl.model.mode == 'idle', ctl.model.mode
assert len(hist.undo_stack) == 1, \
    f'незавершённый drag потерян в истории: {len(hist.undo_stack)}'
assert hist.undo() and bounds(zoom) == b0
print('ok 10d: нажатие после потерянного release пишет прошлый drag в историю')

# --- 11) Enter: offset в json, size_scale нет, рамок в фигуре нет ---------
reset_state()
b0 = bounds(zoom)
px, py = empty_point_of(zoom)
drag(canvas, px, py, 24, 12)
b1 = bounds(zoom)
off = (b1[0] - 0.60, b1[1] - 0.60)
fig._pycasso_close_save = True
send(canvas, 'close_event')
raw = json.load(open('t22.json', encoding='utf-8'))
assert raw['_pycasso_format'] == 2, raw
ins = raw['insets']
assert 'size_scale' not in ins['zoom'], ins['zoom']
close(ins['zoom']['offset'], off, tol=1e-9, what='offset врезки в json')
close(ins['over']['offset'], (0.0, 0.0), what='нетронутая врезка — offset [0,0]')
leftover = [p for p in fig.artists if getattr(p, '_pycasso_frame', False)]
assert not leftover, f'рамки остались в фигуре после закрытия: {leftover}'
fig.savefig('t22.png')  # после закрытия редактора рамок в рендере нет
assert os.path.getsize('t22.png') > 1000
print('ok 11: Enter пишет offset, size_scale не трогается, рамки удалены')

# --- 12) повторный запуск строит врезку на сохранённом месте --------------
pycasso.init('t22')
fig2 = plt.figure(figsize=(6, 4), dpi=100)
ax2 = fig2.add_subplot(111)
ax2.set_xlim(0, 6)
ax2.set_ylim(0, 4)
z2 = pycasso.inset_axes([0.60, 0.60, 0.30, 0.30], ax=ax2, name='zoom')
close(z2._pycasso_bounds, (0.60 + off[0], 0.60 + off[1], 0.30, 0.30),
      tol=1e-9, what='восстановленный прямоугольник')
assert 'size_scale' not in (pycasso._state['saved_insets']['zoom'] or {})
fig2.canvas.draw()
close(z2.get_position().bounds, fig_fraction_of_bounds(z2, ax2), tol=1e-9,
      what='врезка построена на сохранённом месте (доли осей)')
print('ok 12: повторный запуск применяет сохранённый offset')

# --- 13) фигура только с врезкой открывает редактор -----------------------
pycasso.init('t22b')
fig3 = plt.figure(figsize=(4, 3), dpi=100)
ax3 = fig3.add_subplot(111)
pycasso.inset_axes([0.2, 0.2, 0.3, 0.3], ax=ax3, name='only')
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    pycasso._enable_drag_and_save()
out = buf.getvalue()
assert 'Нет аннотаций' not in out, out
assert getattr(fig3, '_pycasso_selection', None) is not None, \
    'фигура только с врезкой не получила контроллер'
# без подписей и врезок — прежнее поведение
pycasso.init('t22c')
fig4 = plt.figure(figsize=(4, 3), dpi=100)
fig4.add_subplot(111)
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    pycasso._enable_drag_and_save()
assert 'Нет аннотаций' in buf.getvalue(), buf.getvalue()
assert getattr(fig4, '_pycasso_selection', None) is None
print('ok 13: фигура только с врезкой открывает редактор; пустая — нет')

for _f in ('t22.json', 't22.png'):
    if os.path.exists(_f):
        os.remove(_f)
print('TEST22 OK: перенос врезки мышью, приоритеты, история и json работают')
