"""Тест 21: pcs.inset_axes — API, имена, реестр и формат json (тикет 01).

Без окон (Agg, без mpl-событий). Покрывает
.scratch/inset-axes/issues/01-inset-axes-api-and-json.md:

- возвращается настоящий Axes, родитель выбирается ax=/gca(), kwargs
  (zorder, transform) доходят до matplotlib, атрибуты _pycasso_* стоят;
- ошибки имени и bounds — ДО создания осей; повтор имени в другой фигуре
  той же сессии тоже ошибка; запись из json — восстановление, не дубликат;
- json формата 2: маркер, секции texts/insets; offset пишется всегда,
  size_scale — только при изменении размера;
- восстановление offset/size_scale при создании, ограничение w/h снизу
  0.05 только при наличии size_scale (offset-запись размер не меняет);
- старый плоский json со всеми тремя формами записей подписей читается;
- _reload_and_apply_positions() применяет прямоугольник к живой врезке.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
for _f in ('inset_api.json', 'inset_save.json', 'inset_restore.json',
           'inset_clamp.json', 'inset_offset_only.json', 'inset_old.json',
           'inset_badformat.json', 'inset_reload.json'):
    if os.path.exists(_f):
        os.remove(_f)

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.axes import Axes
from matplotlib.transforms import Bbox
import pycasso


def close(a, b, tol=1e-9, what=''):
    a = tuple(float(v) for v in a)
    b = tuple(float(v) for v in b)
    assert len(a) == len(b), f'{what}: {a} != {b}'
    assert all(abs(x - y) <= tol for x, y in zip(a, b)), f'{what}: {a} != {b}'


def write_json(name, data):
    with open(name, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)


def read_json(name):
    with open(name, encoding='utf-8') as f:
        return json.load(f)


def expect(exc, fn, *args, **kwargs):
    """Возвращает текст исключения; не тот тип/отсутствие — AssertionError."""
    try:
        fn(*args, **kwargs)
    except exc as e:
        return str(e)
    except Exception as e:
        raise AssertionError(f'ожидался {exc.__name__}, получен '
                             f'{type(e).__name__}: {e}') from e
    raise AssertionError(f'ожидался {exc.__name__}, исключения не было')


def inset_position_in_figure(axins, ax):
    """Прямоугольник врезки в долях фигуры (как axins.get_position())."""
    box = Bbox.from_bounds(*axins._pycasso_bounds).transformed(ax.transAxes)
    return tuple(box.transformed(ax.figure.transFigure.inverted()).bounds)


# --- 1) API: возврат, родитель, kwargs, атрибуты, реестр -------------------
pycasso.init('inset_api')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(121)
ax2 = fig.add_subplot(122)

z = pycasso.inset_axes([0.62, 0.62, 0.35, 0.33], ax=ax, name='zoom',
                       zorder=7)
assert isinstance(z, Axes), type(z)
assert z is not ax and z in ax.child_axes
assert z.get_zorder() == 7, z.get_zorder()
assert z._pycasso_inset is True
assert z._pycasso_name == 'zoom'
assert z._pycasso_parent is ax
assert z._pycasso_editable is True
close(z._pycasso_base_bounds, (0.62, 0.62, 0.35, 0.33), what='base')
close(z._pycasso_bounds, (0.62, 0.62, 0.35, 0.33), what='bounds')
assert z in pycasso._state['insets'], 'врезка не попала в реестр'

# По умолчанию родитель — текущие оси (gca, после add_subplot(122) — ax2).
g = pycasso.inset_axes([0.05, 0.05, 0.2, 0.2], name='gca-inset')
assert g._pycasso_parent is ax2, 'по умолчанию родитель не gca()'

# ax= выбирает другие оси.
o = pycasso.inset_axes([0.1, 0.1, 0.2, 0.2], ax=ax, name='other')
assert o._pycasso_parent is ax

# Явный transform не на parent.transAxes → неизменяемая врезка.
nt = pycasso.inset_axes([0.1, 0.1, 0.2, 0.2], ax=ax, name='data-tr',
                        transform=ax.transData)
assert nt._pycasso_editable is False, 'врезка с чужим transform изменяема'

# Явный transform=parent.transAxes — это тот же прямоугольник, изменяема.
et = pycasso.inset_axes([0.1, 0.1, 0.2, 0.2], ax=ax, name='axes-tr',
                        transform=ax.transAxes)
assert et._pycasso_editable is True
print('ok 1: API, родитель, kwargs, атрибуты и реестр')

# --- 2) Ошибки имени и bounds — до создания осей ---------------------------
fig2 = plt.figure()
ax3 = fig2.add_subplot(111)


def no_new_axes(call):
    # Дочерние оси врезок живут в ax.child_axes, а не в fig.axes.
    n_axes = len(ax.child_axes) + len(ax3.child_axes)
    n_state = len(pycasso._state['insets'])
    msg = call()
    assert len(ax.child_axes) + len(ax3.child_axes) == n_axes, \
        'при ошибке создались оси'
    assert len(pycasso._state['insets']) == n_state, \
        'при ошибке врезка попала в реестр'
    return msg


# Без name — стандартный TypeError Python (keyword-only без значения).
no_new_axes(lambda: expect(TypeError, pycasso.inset_axes,
                           [0.1, 0.1, 0.2, 0.2], ax=ax))
assert '[pycasso]' in no_new_axes(
    lambda: expect(ValueError, pycasso.inset_axes,
                   [0.1, 0.1, 0.2, 0.2], ax=ax, name=''))
assert '[pycasso]' in no_new_axes(
    lambda: expect(TypeError, pycasso.inset_axes,
                   [0.1, 0.1, 0.2, 0.2], ax=ax, name=123))
# Повтор имени в той же фигуре и в другой фигуре той же сессии.
no_new_axes(lambda: expect(ValueError, pycasso.inset_axes,
                           [0.1, 0.1, 0.2, 0.2], ax=ax, name='zoom'))
no_new_axes(lambda: expect(ValueError, pycasso.inset_axes,
                           [0.1, 0.1, 0.2, 0.2], ax=ax3, name='zoom'))
# bounds: не 4 числа / неположительные w,h / строка.
for bad in ([0.1, 0.1, 0.2], [0.1, 0.1, 0.2, 0.2, 0.1], None, 'abcd',
            [0.1, 0.1, 'a', 0.2], ['0.1', '0.1', '0.2', '0.2']):
    msg = no_new_axes(lambda b=bad: expect(ValueError, pycasso.inset_axes,
                                           b, ax=ax, name='bad'))
    assert '[pycasso]' in msg, msg
for bad in ([0.1, 0.1, 0.0, 0.2], [0.1, 0.1, 0.2, -0.1]):
    msg = no_new_axes(lambda b=bad: expect(ValueError, pycasso.inset_axes,
                                           b, ax=ax, name='bad'))
    assert '[pycasso]' in msg, msg
print('ok 2: ошибки имени и bounds — до создания осей')

# --- 3) Сохранение: маркер, секции, offset всегда, size_scale нет --------
plt.close('all')
pycasso.init('inset_save')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
z = pycasso.inset_axes([0.6, 0.6, 0.3, 0.3], name='zoom')
nt = pycasso.inset_axes([0.1, 0.1, 0.2, 0.2], name='data-tr',
                        transform=ax.transData)
pycasso.text(1.0, 1.0, 'подпись')
pycasso._save_positions()

raw = read_json('inset_save.json')
assert raw['_pycasso_format'] == 2, raw
assert set(raw) == {'_pycasso_format', 'texts', 'insets'}, set(raw)
assert raw['texts']['подпись'] == {'offset': [0.0, 0.0]}, raw['texts']
assert raw['insets']['zoom'] == {'offset': [0.0, 0.0]}, raw['insets']
assert 'scale' not in raw['insets']['zoom']
assert 'data-tr' not in raw['insets'], 'неизменяемая врезка попала в json'
assert 'data-tr' not in pycasso._state['saved_insets']
print('ok 3: json формата 2, offset пишется, size_scale у нетронутой нет')

# --- 4) Восстановление offset/size_scale при создании ---------------------
plt.close('all')
write_json('inset_restore.json', {
    '_pycasso_format': 2,
    'texts': {},
    'insets': {'zoom': {'offset': [-0.02, -0.04],
                        'size_scale': [1.2, 0.5]}},
})
pycasso.init('inset_restore')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
z = pycasso.inset_axes([0.5, 0.5, 0.3, 0.3], name='zoom')
expected = (0.48, 0.46, 0.36, 0.15)
close(z._pycasso_bounds, expected, what='восстановленные bounds')
close(z._pycasso_base_bounds, (0.5, 0.5, 0.3, 0.3), what='base не изменился')
fig.canvas.draw()
got = z.get_position()
close(got.bounds, inset_position_in_figure(z, ax), tol=1e-9,
      what='позиция осей на фигуре')
# Повторное сохранение пишет те же ОТНОСИТЕЛЬНЫЕ значения.
pycasso._save_positions()
entry = read_json('inset_restore.json')['insets']['zoom']
close(entry['offset'], (-0.02, -0.04), what='offset после пересохранения')
close(entry['size_scale'], (1.2, 0.5), what='size_scale после пересохранения')
print('ok 4: offset/size_scale применяются и пересохраняются относительно базы')

# --- 5) Минимум 0.05 только при восстановлении ---------------------------
plt.close('all')
write_json('inset_clamp.json', {
    '_pycasso_format': 2, 'texts': {},
    'insets': {'tiny': {'offset': [0.0, 0.0],
                        'size_scale': [0.01, 0.01]}},
})
pycasso.init('inset_clamp')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
tiny = pycasso.inset_axes([0.5, 0.5, 0.4, 0.4], name='tiny')
close(tiny._pycasso_bounds, (0.5, 0.5, 0.05, 0.05), what='клэмп 0.05')
small = pycasso.inset_axes([0.1, 0.1, 0.01, 0.01], name='small-code')
close(small._pycasso_bounds, (0.1, 0.1, 0.01, 0.01),
      what='прямоугольник из кода не ограничивается')

# Запись только с offset (offset пишется всегда, в т.ч. у нетронутой
# врезки) не должна «инфлировать» осознанно маленький размер из кода.
write_json('inset_offset_only.json', {
    '_pycasso_format': 2, 'texts': {},
    'insets': {'small': {'offset': [0.0, 0.0]}},
})
pycasso.init('inset_offset_only')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
small = pycasso.inset_axes([0.1, 0.1, 0.01, 0.01], name='small')
close(small._pycasso_bounds, (0.1, 0.1, 0.01, 0.01),
      what='offset-запись не меняет размер из кода')
pycasso._save_positions()
entry = read_json('inset_offset_only.json')['insets']['small']
assert 'size_scale' not in entry, entry
print('ok 5: 0.05 применяется только к size_scale, а не к offset-записи')

# --- 6) Старый плоский json: все три формы записей подписей ---------------
plt.close('all')
write_json('inset_old.json', {
    'текст A': [2.5, 1.5],                                  # абсолютная позиция
    'аннот B': {'text': [4.5, 3.0], 'tip': [3.0, 1.0]},      # старый dict
    'текст C': {'offset': [0.5, 0.5]},                      # уже смещение
})
pycasso.init('inset_old')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
a = pycasso.text(1.0, 1.0, 'текст A')
b = pycasso.annotate('аннот B', xy=(1.0, 1.0), xytext=(1.0, 1.0),
                     arrowprops=dict(arrowstyle='->'))
c = pycasso.text(2.0, 2.0, 'текст C')
assert pycasso._state['saved_insets'] == {}, 'в старом json появились врезки'
close(a.get_position(), (2.5, 1.5), what='абсолютная позиция текста')
close(b.get_position(), (4.5, 3.0), what='абсолютная позиция аннотации')
close(b.xy, (3.0, 1.0), what='абсолютный кончик')
close(c.get_position(), (2.5, 2.5), what='смещение из старого json')
# Пересохранение переводит всё в формат 2 (смещения от базы).
pycasso._save_positions()
raw = read_json('inset_old.json')
assert raw['_pycasso_format'] == 2 and raw['insets'] == {}, raw
close(raw['texts']['текст A']['offset'], (1.5, 0.5), what='A → offset')
close(raw['texts']['аннот B']['offset'], (3.5, 2.0), what='B → offset')
close(raw['texts']['аннот B']['tip_offset'], (2.0, 0.0), what='B → tip_offset')
print('ok 6: старый плоский json читается, подписи работают как раньше')

# --- 6b) Неизвестная версия формата: не читаем как плоский словарь --------
plt.close('all')
write_json('inset_badformat.json', {
    '_pycasso_format': 3, 'texts': {'x': {'offset': [1.0, 1.0]}},
    'insets': {},
})
pycasso.init('inset_badformat')
assert pycasso._state['saved'] == {}, pycasso._state['saved']
assert pycasso._state['saved_insets'] == {}, pycasso._state['saved_insets']
print('ok 6b: файл чужой версии не читается как старый плоский json')

# --- 7) _reload_and_apply_positions применяет прямоугольник к живой врезке -
plt.close('all')
write_json('inset_reload.json', {
    '_pycasso_format': 2, 'texts': {}, 'insets': {},
})
pycasso.init('inset_reload')
fig = plt.figure(figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
z = pycasso.inset_axes([0.5, 0.5, 0.3, 0.3], name='zoom')
assert z._pycasso_bounds == (0.5, 0.5, 0.3, 0.3)
# Имитация результата subprocess-редактора: в файле новый прямоугольник.
write_json('inset_reload.json', {
    '_pycasso_format': 2, 'texts': {},
    'insets': {'zoom': {'offset': [0.1, 0.05],
                        'size_scale': [0.5, 2.0]}},
})
pycasso._reload_and_apply_positions()
expected = (0.6, 0.55, 0.15, 0.6)
close(z._pycasso_bounds, expected, what='bounds после reload')
fig.canvas.draw()
close(z.get_position().bounds, inset_position_in_figure(z, ax), tol=1e-9,
      what='позиция осей после reload')
print('ok 7: reload применяет прямоугольник к уже созданной врезке')

plt.close('all')
for _f in ('inset_api.json', 'inset_save.json', 'inset_restore.json',
           'inset_clamp.json', 'inset_offset_only.json', 'inset_old.json',
           'inset_badformat.json', 'inset_reload.json'):
    if os.path.exists(_f):
        os.remove(_f)
print('TEST21 OK: inset_axes — API, имена, реестр, json формата 2 и '
      'восстановление')
