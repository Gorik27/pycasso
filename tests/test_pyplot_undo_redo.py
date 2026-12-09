"""Тест 18: Ctrl+Z / Ctrl+Y в pyplot-ветке на TkAgg (тикет 03
keyboard-history): backend уже GUI, редактор = plt.show().

Проверки:
- drag текста (синтетика MouseEvent) → Ctrl+Z по key_press_event возвращает
  позицию ДО drag; Ctrl+Y повторяет;
- Tk-путь (bind на Toplevel) — event_generate('<Control-z>') в живом
  mainloop, при фокусе на окне, а не на canvas;
- подписка хранится парой (canvas, cid); повторная привязка не дублирует;
- мультивыделение откатывается ОДНИМ шагом;
- история очищается при закрытии окна (Enter): undo после close — пуст.
"""
import os, sys, json
for k in ('_PYCASSO_AUTOCLOSE_MS', '_PYCASSO_DEBUG_GEOM'):
    os.environ.pop(k, None)
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import matplotlib
matplotlib.use('TkAgg')
import matplotlib.pyplot as plt
from matplotlib.backend_bases import KeyEvent, MouseEvent
import pycasso

if os.path.exists('t18.json'):
    os.remove('t18.json')
fig = pycasso.figure('t18', figsize=(6, 4), dpi=100)
ax = fig.add_subplot(111)
ax.set_xlim(0, 6)
ax.set_ylim(0, 4)
a = pycasso.text(1.0, 1.0, 'текст A', fontsize=10)
b = pycasso.text(4.0, 3.0, 'текст B', fontsize=10)

pycasso.interactive()          # pyplot-ветка: drag + Esc + Ctrl+Z/Ctrl+Y
canvas = fig.canvas
canvas.draw()
hist = pycasso._editor_history


def send(canvas, name, x=None, y=None, button=1, key=None):
    ev = MouseEvent(name, canvas, x, y, button=button, key=key)
    canvas.callbacks.process(name, ev)


def press(k):
    """Нажатие клавиши в мапе matplotlib ('ctrl+z' / 'ctrl+y')."""
    canvas.callbacks.process('key_press_event',
                             KeyEvent('key_press_event', canvas, k))


def bbox_px(art):
    canvas.draw()
    bb = art.get_window_extent(canvas.get_renderer())
    return (bb.x0, bb.y0, bb.width, bb.height)


def center_px(art):
    x, y, w, h = bbox_px(art)
    return (x + w / 2, y + h / 2)


def deselect():
    send(canvas, 'button_press_event', 400, 50)
    send(canvas, 'button_release_event', 400, 50)


def drag_text(art, dx=30, dy=20):
    cx, cy = center_px(art)
    p0 = art.get_position()
    send(canvas, 'button_press_event', cx, cy)
    send(canvas, 'motion_notify_event', cx + dx, cy + dy)
    send(canvas, 'button_release_event', cx + dx, cy + dy)
    return p0


# --- 1) canvas-путь: key_press_event 'ctrl+z' / 'ctrl+y' ------------------
p_a0 = drag_text(a)
p_a1 = a.get_position()
assert p_a1 != p_a0, 'drag не сместил текст'
assert len(hist.undo_stack) == 1, 'drag не попал в историю'
press('ctrl+z')
assert a.get_position() == p_a0, \
    f'Ctrl+Z не вернул позицию: {a.get_position()} != {p_a0}'
press('ctrl+y')
assert a.get_position() == p_a1, 'Ctrl+Y не повторил перемещение'
press('ctrl+shift+z')            # дубль redo
assert a.get_position() == p_a1

# --- 2) подписка парой (canvas, cid); повтор не дублирует ------------------
cid = getattr(fig, '_pycasso_hist_cid', None)
assert isinstance(cid, tuple) and cid[0] is canvas and isinstance(cid[1], int), \
    f'подписка не пара (canvas, cid): {cid!r}'
pycasso._bind_history_keys_to_windows()
assert getattr(fig, '_pycasso_hist_cid') == cid, 'повторная привязка дублирует'

# --- 3) мультивыделение — один шаг undo ------------------------------------
deselect()
hist.reset()
ca, cb = center_px(a), center_px(b)
send(canvas, 'button_press_event', *ca, key='control')
send(canvas, 'button_release_event', *ca, key='control')
send(canvas, 'button_press_event', *cb, key='control')
send(canvas, 'button_release_event', *cb, key='control')
pa, pb = a.get_position(), b.get_position()
send(canvas, 'button_press_event', *cb)
send(canvas, 'motion_notify_event', cb[0] + 30, cb[1] + 20)
send(canvas, 'button_release_event', cb[0] + 30, cb[1] + 20)
assert a.get_position() != pa and b.get_position() != pb, 'группа не поехала'
assert len(hist.undo_stack) == 1, 'группа записана не одним действием'
press('ctrl+z')
assert a.get_position() == pa and b.get_position() == pb, \
    'undo мультивыделения не вернул оба объекта'

# --- 4) Tk-путь (bind на Toplevel) в живом mainloop + закрытие -------------
p_tk0 = drag_text(a)             # новое действие для отмены через bind
assert a.get_position() != p_tk0

win = canvas.manager.window
assert win is not None
# Привязка истории на Toplevel зарегистрирована (Tk-путь, §6.6).
assert getattr(win, '_pycasso_hist_bound', False), 'bind истории не установлен'
assert win.bind('<Control-z>'), 'пустой скрипт bind <Control-z>'
assert win.bind('<Return>'), 'пустой скрипт bind <Return> (тикет 04)'

# Живое нажатие <Control-z> воспроизводимо только при латинской 'z' в
# текущей раскладке (на русской keysym 'z' недоступен: Tk отвечает
# 'no keycode for keysym "z"'; Esc/Enter от раскладки не зависят).
try:
    win.tk.call('tk', 'keysymtokeycode', 'z')
    can_press_z = True
except Exception:
    can_press_z = False
print(f'layout check: keysym z {"доступен" if can_press_z else "НЕдоступен"}')

result = {}


def in_mainloop():
    try:
        # цепочка фокуса, как требует Tk-синтетика (§9)
        win.deiconify()
        win.focus_force()
        win.update_idletasks()
        win.update()
        if can_press_z:
            win.event_generate('<Control-z>')
            result['undone'] = (a.get_position() == p_tk0)
        else:
            result['undone'] = None  # проверяется canvas-путём выше
    except Exception as e:
        result['undone'] = False
        result['err'] = repr(e)
    # закрываем окно с сохранением (Enter, тикет 04) — выходим из show
    try:
        win.event_generate('<Return>')
    except Exception:
        pass


win.after(600, in_mainloop)
plt.show(block=True)             # настоящий show из скрипта пользователя

if can_press_z:
    assert result.get('undone') is True, \
        f'Tk bind <Control-z> не сработал: {result}'
# история очищена закрытием окна: undo/redo больше ничего не делают
assert hist.undo() is False and hist.redo() is False, \
    'история пережила закрытие окна'
assert os.path.exists('t18.json'), 'json не записан при закрытии по Enter'
data = json.load(open('t18.json', encoding='utf-8'))['texts']
assert 'текст A' in data and 'текст B' in data

os.remove('t18.json')
print('TEST18 OK: pyplot-ветка TkAgg — Ctrl+Z/Ctrl+Y (canvas и Toplevel), '
      'мультивыделение одним шагом, история очищается при закрытии')
