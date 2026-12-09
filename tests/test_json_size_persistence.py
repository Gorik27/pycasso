"""Тест 16: сохранение изменённого размера в json и восстановление.

Без окон (синтетика mpl-событий через canvas.callbacks.process, как в
test_selection_resize.py). Покрывает тикет
.scratch/selection-resize/issues/02-json-size-persistence.md:

- синтетическое растягивание текста за угол рамки → close_event →
  в json появился коэффициент 'scale'; нетронутый объект поля 'scale'
  не получил;
- новый запуск с этим json (без interactive) строит объект с размером,
  пропорционально равным редакторному — проверка через bbox В ДЮЙМАХ
  фигуры (bbox_px / fig.dpi), не в пикселях окна;
- все три старых формата json ([x, y]; {"text":..., "tip":...};
  {"offset":...}) читаются без исключений, масштаб объектов = 1.0.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for f in ('t16.json', 't16a.json', 't16b.json', 't16c.json'):
    if os.path.exists(f):
        os.remove(f)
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


PAD = 6.0  # выступ рамки за bbox (pycasso _SEL_PAD)


def pad_corner(corner, bb):
    x, y, w, h = bb
    cx = x - PAD if 'w' in corner else x + w + PAD
    cy = y - PAD if 'n' in corner else y + h + PAD
    return (cx, cy)


def bbox_in(art, fig):
    """bbox текста В ДЮЙМАХ фигуры — инвариант §1: не зависит от dpi/окна."""
    fig.canvas.draw()
    bb = art.get_window_extent(fig.canvas.get_renderer())
    return (bb.x0 / fig.dpi, bb.y0 / fig.dpi, bb.width / fig.dpi, bb.height / fig.dpi)


def center_px(bb):
    return (bb[0] + bb[2] / 2, bb[1] + bb[3] / 2)


def scale_object(fig, art, f_target):
    """Выделить art кликом и растянуть за se-угол рамки в f_target раз."""
    canvas = fig.canvas
    bb = art.get_window_extent(canvas.get_renderer())
    bb = (bb.x0, bb.y0, bb.width, bb.height)
    c = center_px(bb)
    send(canvas, 'button_press_event', *c)
    send(canvas, 'button_release_event', *c)
    se = pad_corner('se', bb)
    anchor = (bb[0], bb[1])  # противоположный (неподвижный) угол
    target = (anchor[0] + (se[0] - anchor[0]) * f_target,
              anchor[1] + (se[1] - anchor[1]) * f_target)
    send(canvas, 'button_press_event', *se)
    send(canvas, 'motion_notify_event', *target)
    send(canvas, 'button_release_event', *target)


# --- 1) редактор: растянули A в 2 раза, B не трогали; close → json ------
pycasso.init('t16')
fig1 = plt.figure('t16', figsize=(6, 4), dpi=100)
ax = plt.subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)

a = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)
b = pycasso.annotate('аннот B', xy=(4.0, 2.0),
                     arrowprops=dict(arrowstyle='->'), fontsize=10)
d1 = pycasso.text(2.0, 3.0, 'дубль', fontsize=10)
d2 = pycasso.text(2.5, 3.5, 'дубль', fontsize=10)  # ключ 'дубль#1'

pycasso._enable_drag_and_save()
canvas1 = fig1.canvas
canvas1.draw()

scale_object(fig1, a, 2.0)
scale_object(fig1, d2, 1.5)   # масштаб только у второго дубля
bb_a_ed = bbox_in(a, fig1)
assert abs(a.get_fontsize() / 10.0 - 2.0) < 0.15, \
    f'fontsize в редакторе не вырос вдвое: {a.get_fontsize()}'

# Тикет 04: закрытие без метки = отмена; имитируем Enter (сохранение).
fig1._pycasso_close_save = True
send(canvas1, 'close_event')  # сохранение

raw = json.load(open('t16.json', encoding='utf-8'))['texts']
assert 'scale' in raw['текст A'], f"нет 'scale' у растянутого: {raw['текст A']}"
assert abs(raw['текст A']['scale'] - 2.0) < 0.15, \
    f"коэффициент не тот: {raw['текст A']['scale']}"
assert 'scale' not in raw['аннот B'], \
    f"нетронутый объект не должен иметь 'scale': {raw['аннот B']}"
assert 'offset' in raw['аннот B'], raw['аннот B']
# дубли #N: у каждого свой масштаб (или его отсутствие)
assert 'scale' not in raw['дубль'], f"первый дубль не менялся: {raw['дубль']}"
assert 'scale' in raw['дубль#1'] and abs(raw['дубль#1']['scale'] - 1.5) < 0.15, \
    f"масштаб второго дубля не тот: {raw.get('дубль#1')}"

# --- 2) повторный запуск без interactive: размер из json -----------------
pycasso.init('t16')
fig2 = plt.figure('t16b2', figsize=(6, 4), dpi=100)
ax2 = plt.subplot(111)
ax2.set_xlim(0, 6)
ax2.set_ylim(0, 4)

a2 = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)
b2 = pycasso.annotate('аннот B', xy=(4.0, 2.0),
                      arrowprops=dict(arrowstyle='->'), fontsize=10)

assert abs(a2.get_fontsize() / 10.0 - 2.0) < 0.15, \
    f'масштаб не восстановлен при создании: {a2.get_fontsize()}'
assert abs(b2.get_fontsize() - 10.0) < 1e-9, \
    f'у нетронутого объекта изменился размер: {b2.get_fontsize()}'

# геометрическая идентичность: bbox A в дюймах fig2 ≈ редакторному
bb_a_re = bbox_in(a2, fig2)
for i, (ed, re_) in enumerate(zip(bb_a_ed, bb_a_re)):
    assert abs(ed - re_) < 0.15, \
        f'bbox (дюймы) поплыл по оси {i}: редактор {ed} vs повтор {re_}'

# то же через _reload_and_apply_positions (путь после subprocess)
a2.set_fontsize(10.0)
pycasso._reload_and_apply_positions()
assert abs(a2.get_fontsize() / 10.0 - 2.0) < 0.15, \
    f'_reload_and_apply_positions не вернул масштаб: {a2.get_fontsize()}'

# --- 2б) повторное редактирование: масштаб НАКАПЛИВАЕТСЯ от json ---------
pycasso._enable_drag_and_save()
canvas2 = fig2.canvas
canvas2.draw()
scale_object(fig2, a2, 1.5)   # дожали ×1.5 поверх восстановленных ×2
fig2._pycasso_close_save = True  # тикет 04: эквивалент Enter
send(canvas2, 'close_event')
raw2 = json.load(open('t16.json', encoding='utf-8'))['texts']
assert abs(raw2['текст A']['scale'] - 3.0) < 0.2, \
    f"масштаб не накопился (2.0 * 1.5): {raw2['текст A']['scale']}"

os.remove('t16.json')

# --- 3) старые форматы json: читаются, масштаб 1.0, без исключений -------
old_formats = {
    't16a': {'текст A': [2.5, 1.5], 'аннот B': {'text': [4.5, 3.0],
                                                'tip': [3.0, 1.0]}},
    't16b': {'текст A': {'offset': [0.5, 0.5]}, 'аннот B': {'offset': [0.1, 0.2],
                                                            'tip_offset': [-0.5, 0.0]}},
    't16c': {'текст A': [2.5, 1.5], 'аннот B': {'text': [4.5, 3.0]}},
}
for name, data in old_formats.items():
    with open(f'{name}.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    pycasso.init(name)
    f3 = plt.figure(name + '_f', figsize=(6, 4), dpi=100)
    plt.subplot(111).set_xlim(0, 6); plt.gca().set_ylim(0, 4)
    t3 = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)
    an3 = pycasso.annotate('аннот B', xy=(4.0, 2.0),
                           arrowprops=dict(arrowstyle='->'), fontsize=10)
    assert abs(t3.get_fontsize() - 10.0) < 1e-9, f'{name}: масштаб не 1.0 у текста'
    assert abs(an3.get_fontsize() - 10.0) < 1e-9, f'{name}: масштаб не 1.0 у аннотации'
    plt.close(f3)
    os.remove(f'{name}.json')

print('TEST16 OK: масштаб сохраняется в json, восстанавливается при повторном '
      'запуске; старые форматы читаются с масштабом 1.0')
