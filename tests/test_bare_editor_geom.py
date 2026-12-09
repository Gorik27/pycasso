"""Тест 1: окно редактора сохраняет figsize/dpi (backend Agg, фигура влезает)."""
import os, sys, json
os.environ['_PYCASSO_AUTOCLOSE_MS'] = '1500'
os.environ['_PYCASSO_DEBUG_GEOM'] = '1'
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

print('backend before:', matplotlib.get_backend())
pycasso.init('t1')
fig, ax = plt.subplots(figsize=(10, 7), dpi=123)
ax.plot([0, 1, 2], [0, 1, 4])
ax.set_title('тест геометрии')
pycasso.annotate('растворение Ag', xy=(1, 4), xytext=(0.5, 3))
pycasso.text(0.2, 0.5, 'подпись text', fontsize=14)

ORIG_SIZE = tuple(fig.get_size_inches())
ORIG_DPI = fig.get_dpi()
print('ORIG:', ORIG_SIZE, ORIG_DPI)

# Снимок содержимого окна редактора перед сохранением:
orig_save = pycasso._save_positions
def spy_save():
    try:
        fig.canvas._tkphoto.write('t1_editor_snapshot.png', format='png')
        print('editor snapshot saved')
    except Exception as e:
        print('snapshot failed:', e)
    orig_save()
pycasso._save_positions = spy_save

pycasso.interactive()

after_size = tuple(fig.get_size_inches())
after_dpi = fig.get_dpi()
print('AFTER:', after_size, after_dpi)
assert after_size == ORIG_SIZE, f'figsize изменился: {after_size}'
assert after_dpi == ORIG_DPI, f'dpi изменился: {after_dpi}'
assert matplotlib.get_backend().lower() == 'agg', matplotlib.get_backend()

data = json.load(open('t1.json', encoding='utf-8'))['texts']
print('positions:', data)
assert 'растворение Ag' in data and 'подпись text' in data

from matplotlib import _pylab_helpers
mngs = _pylab_helpers.Gcf.get_all_fig_managers()
assert any(m.canvas.figure is fig for m in mngs), 'фигура не зарегистрирована'
print('canvas after:', type(fig.canvas).__name__,
      '| manager:', type(fig.canvas.manager).__name__)

fig.savefig('t1_final.png', dpi=ORIG_DPI)

# --- второй запуск: json уже есть, позиции должны подставиться ---
pycasso.init('t1')
fig2, ax2 = plt.subplots(figsize=(10, 7), dpi=123)
ax2.plot([0, 1, 2], [0, 1, 4])
ann2 = pycasso.annotate('растворение Ag', xy=(1, 4), xytext=(0.9, 0.9))
pycasso.text(0.2, 0.5, 'подпись text')
# json хранит СМЕЩЕНИЯ от координат вызова; drag'а не было -> смещение
# нулевое, позиция = координаты из вызова ((0.9, 0.9), не (0.5, 3)).
assert tuple(ann2.get_position()) == (0.9, 0.9), \
    f"позиция (база+смещение) не применилась: {ann2.get_position()}"
pycasso.interactive()
assert tuple(fig2.get_size_inches()) == ORIG_SIZE
assert fig2.get_dpi() == ORIG_DPI
print('TEST1 OK (два прохода, геометрия и json в порядке)')
