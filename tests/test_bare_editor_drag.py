"""Тест 2: drag мышью в собственном окне редактора (симуляция Tk-событий)."""
import os, sys, json
os.environ['_PYCASSO_AUTOCLOSE_MS'] = '2500'
os.environ.pop('_PYCASSO_DEBUG_GEOM', None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

pycasso.init('t2')
fig, ax = plt.subplots(figsize=(8, 6), dpi=100)
ax.plot([0, 1], [0, 1])
ann = pycasso.annotate('точка A', xy=(0.5, 0.5), xytext=(0.5, 0.5))

# Перед сохранением (on_close) имитируем перетаскивание мышью:
orig_save = pycasso._save_positions
def spy_save():
    widget = fig.canvas.get_tk_widget()
    widget.update()
    fig.canvas.draw()
    bb = ann.get_window_extent(fig.canvas.get_renderer())
    x0 = (bb.x0 + bb.x1) / 2
    y0_tk = widget.winfo_height() - (bb.y0 + bb.y1) / 2  # y Tk сверху вниз
    dx, dy = 50, 40
    for seq, x, y in [('<ButtonPress-1>', x0, y0_tk),
                      ('<Motion>', x0 + dx, y0_tk - dy),
                      ('<Motion>', x0 + dx, y0_tk - dy),
                      ('<ButtonRelease-1>', x0 + dx, y0_tk - dy)]:
        widget.event_generate(seq, x=int(x), y=int(y))
        widget.update()
    orig_save()
pycasso._save_positions = spy_save

ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
pycasso.interactive()

assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, 'геометрия изменилась'
data = json.load(open('t2.json', encoding='utf-8'))['texts']
newx, newy = data['точка A']['offset']
print('offset after drag:', newx, newy)
assert (newx, newy) != (0.0, 0.0), 'смещение нулевое — drag не сработал'
assert newx > 0, 'текст должен был уйти вправо (положительное смещение)'
assert newy > 0, 'текст должен был уйти вверх (положительное смещение)'
print('TEST2 OK: drag в собственном окне работает')
