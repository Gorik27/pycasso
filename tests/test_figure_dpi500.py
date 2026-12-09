"""Тест 7b: сценарий пользователя буквально — pycasso.figure(name, dpi=500),
oversized-фигура (вписывание в экран через уменьшение dpi), две панели,
подписи с ax; проверяем геометрию и json после редактора.
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if os.path.exists('t7b2.json'):
    os.remove('t7b2.json')
os.environ['_PYCASSO_AUTOCLOSE_MS'] = '2500'
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pycasso

x = [0, 1, 2]
fig = pycasso.figure('t7b2', dpi=500)
assert pycasso._state['json_path'] == 't7b2.json'

ax1 = plt.subplot(121)
ax2 = plt.twinx()
for i in range(3):
    ax1.plot(x, [v + i for v in [1, 2, 3]])
    ax2.plot(x, [v + i for v in [3, 2, 1]])
pycasso.text(0.5, 0.5, 'текст', ax=ax1)

ax3 = plt.subplot(122)
ax3.plot([0, 1], [0, 1])
pycasso.annotate('аннотация', (0.3, 0.3), ax=ax3)  # xy позиционно, как у юзера

ORIG = (tuple(fig.get_size_inches()), fig.get_dpi())
pycasso.interactive()

assert (tuple(fig.get_size_inches()), fig.get_dpi()) == ORIG, \
    f'геометрия изменилась: {(tuple(fig.get_size_inches()), fig.get_dpi())}'
data = json.load(open('t7b2.json', encoding='utf-8'))['texts']
assert set(data) == {'текст', 'аннотация'}, sorted(data)
assert data['текст'] == {'offset': [0.0, 0.0]}, data['текст']
print('json:', json.dumps(data, ensure_ascii=False))
plt.close(fig)
print('TEST7b OK: сценарий с dpi=500 (вписывание в экран) работает')
