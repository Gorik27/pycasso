"""Тест 7: pycasso.figure (init + plt.figure) и параметр ax у annotate/text.

Сценарий пользователя: pycasso.figure('plotname', dpi=...), две панели
(subplot 121 + twinx, subplot 122), подписи через pycasso.text/pycasso.annotate
с указанием ax, drag в окне редактора, сохранение в json в data-координатах
СВОЕЙ пары осей.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.exists('t7.json'):
    os.remove('t7.json')
os.environ['_PYCASSO_AUTOCLOSE_MS'] = '2500'  # читается при импорте pycasso
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

# --- pycasso.figure: init + plt.figure ---
fig = pycasso.figure('t7', figsize=(10, 5), dpi=100)
assert pycasso._state['json_path'] == 't7.json', 'init не вызван по 1-му аргументу'
assert fig.get_label() == 't7', 'имя не передано в plt.figure'
assert fig.get_dpi() == 100

# --- подписи на разных осях, как в сценарии пользователя ---
x = [0, 1, 2]
ax1 = plt.subplot(121)
ax2 = plt.twinx()
for i in range(3):
    ax1.plot(x, [v + i for v in [1, 2, 3]])
    ax2.plot(x, [v + i for v in [3, 2, 1]])
t1 = pycasso.text(0.5, 0.5, 'текст на ax1', ax=ax1)
t2 = pycasso.text(0.25, 0.75, 'текст на ax2', ax=ax2, color='r')

ax3 = plt.subplot(122)
ax3.plot([0, 1], [0, 1])
a3 = pycasso.annotate('аннотация на ax3', xy=(0.3, 0.3), ax=ax3)
a4 = pycasso.annotate('аннотация по gca', xy=(0.5, 0.5))  # без ax -> gca (ax3)

# каждый артист на СВОИХ осях
assert t1.axes is ax1 and t1.figure is fig
assert t2.axes is ax2 and t2.figure is fig
assert a3.axes is ax3 and a3.figure is fig
assert a4.axes is ax3, 'annotate без ax должен использовать gca'
assert len(pycasso._state['annotations']) == 4

# --- drag двух подписей в окне редактора (разные оси, одно окно) ---
orig_save = pycasso._save_positions


def drag(widget, artist, dx, dy):
    renderer = fig.canvas.get_renderer()
    bb = artist.get_window_extent(renderer)
    x0 = (bb.x0 + bb.x1) / 2
    y0_tk = widget.winfo_height() - (bb.y0 + bb.y1) / 2  # y Tk сверху вниз
    for seq, ex, ey in [('<ButtonPress-1>', x0, y0_tk),
                        ('<Motion>', x0 + dx, y0_tk - dy),
                        ('<Motion>', x0 + dx, y0_tk - dy),
                        ('<ButtonRelease-1>', x0 + dx, y0_tk - dy)]:
        widget.event_generate(seq, x=int(ex), y=int(ey))
        widget.update()


def spy_save():
    widget = fig.canvas.get_tk_widget()
    widget.update()
    fig.canvas.draw()
    drag(widget, t1, 50, 40)    # вправо-вверх на осях ax1
    drag(widget, a3, -40, 30)   # влево-вверх на осях ax3
    orig_save()


pycasso._save_positions = spy_save

ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
pycasso.interactive()  # одно окно на фигуру (обе панели), автозакрытие через 2.5 c

# --- проверки после закрытия редактора ---
assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, 'геометрия изменилась'
data = json.load(open('t7.json', encoding='utf-8'))
assert set(data) == {'текст на ax1', 'текст на ax2',
                     'аннотация на ax3', 'аннотация по gca'}, sorted(data)

x1, y1 = data['текст на ax1']
assert x1 > 0.5 and y1 > 0.5, f't1 не сдвинулся вправо-вверх: {x1}, {y1}'
assert 0 <= x1 <= ax1.get_xlim()[1], 'позиция t1 вне data-координат ax1'

x3, y3 = data['аннотация на ax3']
assert x3 < 0.35 and y3 > 0.35, f'a3 не сдвинулся влево-вверх: {x3}, {y3}'
assert 0 <= x3 <= 1 and 0 <= y3 <= 1, 'позиция a3 вне data-координат ax3'

assert data['текст на ax2'] == [0.25, 0.75], data['текст на ax2']
a4p = data['аннотация по gca']
assert abs(a4p[0] - 0.555) < 1e-6 and abs(a4p[1] - 0.555) < 1e-6, a4p  # xy + 5% пролёта
print('json:', json.dumps(data, ensure_ascii=False))

# --- pycasso.figure(num=...) и вызов без num ---
fig2 = pycasso.figure(num='t7b')
assert pycasso._state['json_path'] == 't7b.json'
assert pycasso._state['annotations'] == [], 'повторный pycasso.figure не сбросил сессию'
json_path_before = pycasso._state['json_path']
fig3 = pycasso.figure(figsize=(4, 3))  # без num — сессия не меняется
assert pycasso._state['json_path'] == json_path_before
assert fig3 is not None
plt.close(fig2)
plt.close(fig3)
print('TEST7 OK: pycasso.figure + параметр ax у annotate/text работают')
