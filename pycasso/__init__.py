"""
pycasso — интерактивное редактирование подписей на графиках matplotlib.

Первый запуск скрипта:
    pycasso.figure('plotname', dpi=500)  # как plt.figure, но инициализирует сессию
    ...
    pycasso.text(...) / pycasso.annotate(...)   # подписи для правки
    pycasso.interactive()
    plt.show()
открывается окно редактора: подписи перетаскиваются мышью, Enter
(или автозакрытие) сохраняет позиции в plotname.json, Esc и крестик —
отмена без записи (состояние возвращается к моменту открытия). У аннотаций со
стрелкой (annotate с arrowprops) мышью двигается и кончик стрелки —
хвататься курсором надо рядом с остриём.

Повторные запуски (interactive() закомментирован) рисуют статично по
сохранённым позициям — точно как было выровнено.
"""

import os
import sys
import json
import numbers
import warnings
import subprocess


def _get_unhooked_popen():
    """
    Возвращает оригинальный subprocess.Popen, обходя перехват в Spyder.
    (Нужен только для запасного subprocess-режима.)
    """
    try:
        from spydercustomize import SubprocessPopen
    except ImportError:
        return subprocess.Popen
    else:
        try:
            return SubprocessPopen.__bases__[0]
        except Exception:
            return subprocess.Popen


def _env(*names, default=None):
    """Значение первой существующей переменной окружения (для совместимости
    имён со старыми версиями библиотеки)."""
    for n in names:
        v = os.environ.get(n)
        if v is not None:
            return v
    return default


# ---- Критично: до импорта pyplot задаём backend для subprocess-редактора ----
_INTERACTIVE_MODE = _env('_PYCASSO_INTERACTIVE', '_PLTA_INTERACTIVE') == '1'
if _INTERACTIVE_MODE:
    os.environ.setdefault('MPLBACKEND', _env('_PYCASSO_BACKEND',
                                             '_PLTA_BACKEND', default='TkAgg'))

# ---- Служебные настройки (для тестов/диагностики; в обычной работе не нужны) ----
# _PYCASSO_AUTOCLOSE_MS=N  — закрыть окно редактора автоматически через N мс;
# _PYCASSO_DEBUG_GEOM=1    — печатать figsize/dpi/размер canvas во время правки.
# (старые имена _PLTA_* тоже читаются)
try:
    _AUTOCLOSE_MS = int(_env('_PYCASSO_AUTOCLOSE_MS', '_PLTA_AUTOCLOSE_MS',
                             default='0') or 0)
except ValueError:
    _AUTOCLOSE_MS = 0
_DEBUG_GEOM = _env('_PYCASSO_DEBUG_GEOM', '_PLTA_DEBUG_GEOM') == '1'

import matplotlib
import matplotlib.pyplot as plt
from matplotlib.text import Annotation, Text
from matplotlib.transforms import Bbox

# ---------------------------------------------------------------------------
# Backend'ы, которые умеют открывать настоящие интерактивные окна.
#
# КЛЮЧЕВОЙ МОМЕНТ: в Spyder (и Jupyter) matplotlib.get_backend() возвращает
# 'module://matplotlib_inline.backend_inline' — это inline-режим: фигуры
# рендерятся статичными картинками в консоль/панель Plots, окна он открыть
# не может. Прежняя версия библиотеки считала его "интерактивным" (строка не
# попадала в _STATIC_BACKENDS), поэтому interactive() в Spyder уходил в ветку
# "backend уже интерактивный", просто вешал drag на inline-картинку, а до
# subprocess-редактора дело даже не доходило. Поэтому все манипуляции с
# CREATE_NEW_CONSOLE, startupinfo и pythonw.exe ничего и не меняли.
#
# ВАЖНО: на машине со Spyder почти всегда установлен PyQt/PySide, поэтому
# в обычном ТЕРМИНАЛЕ matplotlib по умолчанию выбирает QtAgg (Qt имеет
# приоритет над Tk при auto-разрешении backend'а). Все ветки "backend уже
# интерактивный" обязаны работать не только с Tk.
# ---------------------------------------------------------------------------
_GUI_BACKENDS = {
    'qtagg', 'qt5agg', 'qt6agg', 'qtcairo',
    'tkagg', 'tkcairo',
    'wxagg', 'wx', 'wxcairo',
    'gtk3agg', 'gtk3cairo', 'gtk4agg', 'gtk4cairo',
    'macosx',
}

_state = {
    'name': None,
    'json_path': None,
    'annotations': [],   # [(annotation, key), ...]
    'saved': {},         # {key: [x, y]} либо {key: {'text': [x, y], 'tip': [x, y]}}
    'counter': {},       # для уникальных ключей при дублях текста
    # Врезки (pcs.inset_axes) хранятся отдельно от подписей: порядок и
    # числовые идентификаторы подписей в контроллере не должны меняться.
    'insets': [],        # [Axes, ...] — все врезки сессии (включая неизменяемые)
    'saved_insets': {},  # {name: {'offset': [...], 'size_scale': [...]?}}
}


# Версия формата файла сессии: 2 — секции texts/insets и служебный маркер.
# Файл без маркера читается как старый плоский словарь подписей (§4).
_SESSION_FORMAT_VERSION = 2
# Минимум ширины/высоты врезки при восстановлении из json — тот же, что
# применяется при интерактивном ресайзе (тикет 03), доли родительских осей.
_INSET_MIN_SIZE = 0.05


def _editable_figs():
    """Фигуры, на которых есть что редактировать.

    Это фигуры с подписями pycasso и/или с редактируемыми врезками
    (``pcs.inset_axes`` с transform по умолчанию). Фигура только с
    врезкой — тоже редактор: иначе врезку нельзя было бы сдвинуть.
    """
    figs = []
    for ann, _k in _state['annotations']:
        f = getattr(ann, 'figure', None)
        if f is not None and all(f is not g for g in figs):
            figs.append(f)
    for axins in _state['insets']:
        if not getattr(axins, '_pycasso_editable', False):
            continue
        f = getattr(axins, 'figure', None)
        if f is not None and all(f is not g for g in figs):
            figs.append(f)
    return figs


def _has_editable():
    """Есть ли в сессии что редактировать — по РЕЕСТРУ, без фигур.

    Guard в ``interactive()`` исторически проверял сам реестр подписей;
    ``_editable_figs()`` собирает фигуры и может оказаться пустым, если
    у зарегистрированного артиста нет фигуры (так бывает в тестах с
    синтетическими артистами). Врезки учитываются только редактируемые.
    """
    if _state['annotations']:
        return True
    return any(getattr(axins, '_pycasso_editable', False)
               for axins in _state['insets'])


class _InsetBoundsLocator:
    """Локатор прямоугольника врезки в долях родительских осей.

    Свой вместо приватного matplotlib.axes._base._TransformedBoundsLocator:
    не зависит от приватного API (AGENTS.md §6.5, §7.11). Локатор
    вызывается на каждом draw и возвращает Bbox в координатах фигуры —
    так же, как это делает Axes.inset_axes при создании.
    """

    def __init__(self, bounds, transform):
        self.bounds = [float(v) for v in bounds]
        self.transform = transform

    def __call__(self, ax, renderer):
        # Как _TransformedBoundsLocator matplotlib: результат — в долях
        # фигуры (get_position() у осей), а не в пикселях. transSubfigure
        # (mpl 3.10) — ближайшая фигура/подфигура; fallback для 3.8/3.9.
        try:
            fig = ax.get_figure(root=False)
        except TypeError:
            fig = ax.figure
        fig_trans = getattr(fig, 'transSubfigure', None)
        if fig_trans is None:
            fig_trans = fig.transFigure
        return Bbox.from_bounds(*self.bounds).transformed(
            self.transform - fig_trans)


def _restored_inset_bounds(base, entry):
    """Прямоугольник врезки с учётом записи из секции ``insets``.

    base — (x0, y0, w, h) из вызова в долях родительских осей; entry —
    {'offset': [dx, dy], 'size_scale': [sw, sh]?}. offset аддитивен к
    x0/y0, size_scale — множитель w/h.

    Минимум _INSET_MIN_SIZE применяется только при наличии size_scale:
    поле пишется лишь после реального изменения размера (тикет 03),
    поэтому размер, заданный в коде, не «инфлируется» одной записью
    offset (offset пишется всегда, даже у нетронутой врезки).
    """
    off = entry.get('offset')
    size = entry.get('size_scale')
    if off is None:
        off = [0.0, 0.0]
    if not isinstance(off, (list, tuple)) or len(off) != 2:
        raise ValueError('offset должен быть парой чисел')
    x0 = float(base[0]) + float(off[0])
    y0 = float(base[1]) + float(off[1])
    w = float(base[2])
    h = float(base[3])
    if size is not None:
        if not isinstance(size, (list, tuple)) or len(size) != 2:
            raise ValueError('size_scale должен быть парой чисел')
        w = max(w * float(size[0]), _INSET_MIN_SIZE)
        h = max(h * float(size[1]), _INSET_MIN_SIZE)
    return (x0, y0, w, h)


def _apply_inset_bounds(axins, bounds):
    """Применяет прямоугольник (доли родительских осей) к живой врезке.

    set_position() при живом локаторе бесполезен: ближайший draw вернёт
    позицию из локатора. Поэтому ставим свой локатор на parent.transAxes;
    он пересчитывает прямоугольник на каждом draw.
    """
    bounds = tuple(float(v) for v in bounds)
    parent = getattr(axins, '_pycasso_parent', None)
    if parent is None:
        raise RuntimeError('у врезки нет _pycasso_parent')
    axins._pycasso_bounds = bounds
    axins.set_axes_locator(_InsetBoundsLocator(bounds, parent.transAxes))


def _read_session_file(path):
    """Читает файл сессии; возвращает (saved_texts, saved_insets).

    Формат 2 (§4):
        {"_pycasso_format": 2, "texts": {...}, "insets": {...}}
    Файл без маркера — старый плоский словарь подписей; врезок в нём нет.
    """
    with open(path, 'r', encoding='utf-8') as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        print(f"[pycasso] {path}: файл сессии не словарь — позиции не "
              "загружены.")
        return {}, {}
    version = raw.get('_pycasso_format')
    if version is not None:
        if version != _SESSION_FORMAT_VERSION:
            # Маркер есть, но версия чужая: читать такое как плоский словарь
            # подписей нельзя — ключи texts/insets стали бы подписями.
            print(f"[pycasso] {path}: формат файла сессии {version!r} не "
                  f"поддерживается (ожидается {_SESSION_FORMAT_VERSION}) — "
                  "позиции не загружены.")
            return {}, {}
        texts = raw.get('texts') or {}
        insets = raw.get('insets') or {}
        if not isinstance(texts, dict) or not isinstance(insets, dict):
            print(f"[pycasso] {path}: секции texts/insets повреждены — "
                  "позиции не загружены.")
            return {}, {}
        return texts, insets
    return raw, {}


# ---------- Классы аннотации и текста ----------

class _InteractiveMixin:
    """Общий интерфейс перетаскивания для Annotation и Text."""

    def enable_dragging(self):
        if self._draggable is None:
            self._draggable = _Draggable(self)

    def disable_dragging(self):
        if self._draggable is not None:
            self._draggable.disconnect()
            self._draggable = None


class InteractiveAnnotation(_InteractiveMixin, Annotation):
    def __init__(self, text, xy, xytext=None, **kwargs):
        if 'textcoords' not in kwargs:
            kwargs['textcoords'] = 'data'
        super().__init__(text, xy, xytext=xytext, **kwargs)
        self._draggable = None
        # Закреплён ли кончик стрелки (его перетащили мышью или взяли из
        # json): закреплённые кончики сохраняются в json как {'text': ...,
        # 'tip': ...} и при следующих запусках ставятся в сохранённую точку.
        # Нетронутый кончик остаётся динамическим (из аргумента xy вызова).
        self._pycasso_tip_pinned = False


class InteractiveText(_InteractiveMixin, Text):
    """Обычный plt.text, который умеет перетаскиваться мышью."""

    def __init__(self, x, y, text, **kwargs):
        super().__init__(x, y, text, **kwargs)
        self._draggable = None


class _Draggable:
    # Радиус (px канваса), в котором клик возле острия захватывает КОНЧИК
    # стрелки, а не текст. Дальше от острия клик по стрелке/тексту двигает
    # текст, как и раньше.
    TIP_GRAB_PX = 12

    def __init__(self, ann):
        self.ann = ann
        # press: ('text', (x0, y0), xp, yp) — тянем текст (позицию артиста);
        #        ('tip', (x0, y0), (xp, yp)) — тянем кончик стрелки (ann.xy).
        self.press = None
        # Снимок «до» для истории (undo/redo): берётся при захвате,
        # попадает в стек при отпускании кнопки — см. _EditorHistory.
        self._hist_before = None
        # Признак, что бэкенд в этом drag'е сообщал реальное состояние
        # кнопок (см. _on_motion): пустой набор тогда = release потерян.
        self._buttons_seen = False
        canvas = ann.figure.canvas
        self.cids = [
            canvas.mpl_connect('button_press_event', self._on_press),
            canvas.mpl_connect('motion_notify_event', self._on_motion),
            canvas.mpl_connect('button_release_event', self._on_release),
        ]

    def _event_in_artist_coords(self, event):
        """
        Позиция курсора В ТЕХ координатах, в которых артист хранит позицию
        (get_position/set_position).

        Для Annotation matplotlib при отрисовке сам подставляет transform
        согласно textcoords (data -> transData, 'axes fraction' -> transAxes),
        а у обычного Text трансформация — та, что задана при создании
        (по умолчанию тоже transData). Поэтому берём обратную трансформацию
        самого артиста: drag одинаково корректно работает для данных,
        для transform=ax.transAxes, для textcoords='axes fraction' и для
        текста, лежащего за пределами осей.
        """
        try:
            inv = self.ann.get_transform().inverted()
            xd, yd = inv.transform((event.x, event.y))
            return float(xd), float(yd)
        except Exception:
            # экзотический/необратимый transform — запасной вариант (data-коорд.)
            return event.xdata, event.ydata

    # ------ кончик стрелки (ann.xy в системе координат xycoords) ------

    def _tip_display(self):
        """Текущая позиция кончика (ann.xy) в пикселях канваса или None."""
        try:
            renderer = self.ann.figure.canvas.get_renderer()
            return self.ann._get_position_xy(renderer)
        except Exception:
            return None

    def _display_to_xycoords(self, ex, ey):
        """
        Пиксели канваса -> те координаты, в которых хранится ann.xy.

        Обратное преобразование к _get_xy_transform — оно поддерживает все
        варианты xycoords ('data', 'axes fraction', 'figure fraction',
        точки/пиксели, кортежи, Artist и т.д.). При неудаче
        (необратимый/экзотический transform) возвращаем None: кончик этой
        аннотации просто нельзя перетащить, текст тянется как раньше.
        """
        try:
            renderer = self.ann.figure.canvas.get_renderer()
            tr = self.ann._get_xy_transform(renderer, self.ann.xycoords)
            x, y = tr.inverted().transform((ex, ey))
            return float(x), float(y)
        except Exception:
            return None

    def _on_press(self, event):
        if _selection_suppress[0]:
            return  # нажатие захвачено выделением (рамка/группа) — см. контроллер
        if event.x is None or event.y is None:
            return
        if self.press is not None:
            # Предыдущий drag не завершился (потерянный release): фиксируем
            # его в истории до нового захвата.
            self._finish_drag()
        self._buttons_seen = False
        # 1) Кончик стрелки: клик рядом с остриём имеет приоритет над текстом.
        if getattr(self.ann, 'arrow_patch', None) is not None:
            tip = self._tip_display()
            if tip is not None:
                grab = self.TIP_GRAB_PX ** 2
                if (event.x - tip[0]) ** 2 + (event.y - tip[1]) ** 2 <= grab:
                    target = self._display_to_xycoords(event.x, event.y)
                    if target is not None:
                        # Пока тянут кончик, аннотацию не клиппим по осям:
                        # иначе при выходе острия за пределы осей она
                        # исчезла бы прямо во время перетаскивания.
                        try:
                            self.ann.set_annotation_clip(False)
                        except Exception:
                            pass
                        self.press = ('tip', tuple(self.ann.xy), target)
                        self._hist_before = _hist_state(self.ann)
                        return
        # 2) Текст (клик по тексту или по телу стрелки — как раньше).
        contains, _ = self.ann.contains(event)
        if not contains:
            return
        xd, yd = self._event_in_artist_coords(event)
        if xd is None or yd is None:
            return
        self.press = ('text', self.ann.get_position(), xd, yd)
        self._hist_before = _hist_state(self.ann)

    def _on_motion(self, event):
        if _selection_suppress[0]:
            return  # идёт групповое перемещение/масштабирование выделения
        buttons = getattr(event, 'buttons', None)
        if buttons:
            self._buttons_seen = True
        elif self.press is not None and self._buttons_seen:
            # release потерялся (кнопку отпустили вне канваса): иначе
            # подпись продолжала бы ехать за курсором до следующего клика.
            self._finish_drag()
            return
        if self.press is None or event.x is None or event.y is None:
            return
        if self.press[0] == 'tip':
            target = self._display_to_xycoords(event.x, event.y)
            if target is None:
                return
            (x0, y0), (xp, yp) = self.press[1], self.press[2]
            try:
                # Двигаем на дельту от начального клика (без прыжка к курсору).
                self.ann.xy = (x0 + target[0] - xp, y0 + target[1] - yp)
            except Exception:
                return
            self.ann._pycasso_tip_pinned = True
            self.ann.figure.canvas.draw_idle()
            return
        xd, yd = self._event_in_artist_coords(event)
        if xd is None or yd is None:
            return
        (x0, y0), xp, yp = self.press[1], self.press[2], self.press[3]
        self.ann.set_position((x0 + xd - xp, y0 + yd - yp))
        self.ann.figure.canvas.draw_idle()

    def _finish_drag(self):
        # Завершилась операция drag: действие попадает в историю undo/redo
        # целиком (промежуточные motion не дробятся). Если состояния не
        # изменилось (клик без движения), push ничего не запишет.
        # Зовётся и из _on_release, и из _on_motion при потерянном release.
        if self._hist_before is not None:
            _editor_history.push([(self.ann, self._hist_before)])
            self._hist_before = None
        self.press = None
        self._buttons_seen = False

    def _on_release(self, event):
        self._finish_drag()

    def disconnect(self):
        for cid in self.cids:
            self.ann.figure.canvas.mpl_disconnect(cid)
        self._hist_before = None


# ---------------------------------------------------------------------------
# Выделение рамкой, мультивыделение, пропорциональное изменение размера.
#
# Первоисточник модели — прототип
# prototype_selection/prototype_selection_resize.html (модуль makeScene /
# pointerDown / pointerMove / beginScale / pointerUp, groupBBox, handleAt).
# Логика выделения и масштабирования вынесена в чистый класс
# _SelectionModel (только арифметика над прямоугольниками в пикселях
# канваса, никаких Tk/matplotlib-зависимостей); _SelectionController
# связывает её с конкретной фигурой: отображает bbox артистов в модель,
# применяет результаты модели обратно (позиция — через обратную
# трансформацию самого артиста, см. §6.4 AGENTS.md; размер текста —
# через fontsize), и рисует рамки выделения временными artists.
# ---------------------------------------------------------------------------

_SEL_MIN_SIZE = 18.0      # минимальный размер объекта при сжатии, px
_SEL_MIN_SCALE = 0.05     # нижняя граница общего коэффициента сжатия
_SEL_PAD = 6.0            # выступ рамки за bbox, px
_SEL_HANDLE_GRAB = 8.0    # радиус захвата углового маркера, px
_SEL_DRAG_THRESHOLD = 3.0 # порог начала перемещения, px
_SEL_COLOR = '#2563eb'    # цвет рамки/маркеров
_SEL_HANDLE_SIZE = 10.0   # размер квадратного маркера, px

# Пока True, обычный per-артистный _Draggable не реагирует на события:
# нажатие захвачено выделением (групповое перемещение или масштабирование).
_selection_suppress = [False]


# ---------------------------------------------------------------------------
# История действий редактора: Ctrl+Z (undo) / Ctrl+Y (redo).
# Тикет .scratch/keyboard-history/issues/01-undo-redo-bare-editor.md.
#
# «Действие» — одна завершённая операция редактирования: drag текста или
# кончика стрелки (от нажатия до отпускания кнопки), групповое перемещение
# или масштабирование выделения. Снимок «до» берётся в момент захвата
# (press), «после» — при отпускании (release); промежуточные motion-события
# в историю не пишутся — действие не дробится.
#
# Состояние артиста — только его СОБСТВЕННЫЕ атрибуты: позиция текста в
# координатах вызова (get_position), позиция кончика ann.xy (в xycoords,
# если он был закреплён — с флагом _pycasso_tip_pinned) и накопленный
# коэффициент размера _pycasso_scale. Те же инварианты, что при
# сохранении/восстановлении из json (§4 AGENTS.md): никаких пересчётов
# в пиксели, отмена возвращает фактические атрибуты артиста
# (set_position / xy / set_fontsize = base_fontsize × коэффициент).
# Новое действие после undo отрезает «красную» часть стека.
# ---------------------------------------------------------------------------

def _hist_state(art):
    """Снимок состояния объекта для истории.

    Для подписи/аннотации — позиция текста, xy кончика (или None),
    закреплён ли кончик и коэффициент размера. Для врезки — её
    прямоугольник в долях родительских осей (тип объекта различается по
    атрибуту ``_pycasso_inset``).
    """
    if getattr(art, '_pycasso_inset', False):
        b = getattr(art, '_pycasso_bounds', None)
        return {'kind': 'inset',
                'bounds': tuple(float(v) for v in b) if b is not None else None}
    pos = tuple(float(v) for v in art.get_position())
    tip, pinned = None, False
    if getattr(art, 'arrow_patch', None) is not None:
        try:
            tip = tuple(float(v) for v in art.xy)
            pinned = bool(getattr(art, '_pycasso_tip_pinned', False))
        except Exception:
            tip = None
    scale = float(getattr(art, '_pycasso_scale', 1.0))
    return {'kind': 'text', 'pos': pos, 'tip': tip, 'tip_pinned': pinned,
            'scale': scale}


def _hist_equal(a, b):
    """Сравнение двух _hist_state с точностью до машинного эпсилона."""
    if a.get('kind') != b.get('kind'):
        return False
    if a.get('kind') == 'inset':
        ba, bb = a.get('bounds'), b.get('bounds')
        if (ba is None) != (bb is None):
            return False
        if ba is None:
            return True
        return all(abs(u - v) <= 1e-12 for u, v in zip(ba, bb))
    for u, v in zip(a['pos'], b['pos']):
        if abs(u - v) > 1e-12:
            return False
    if a['tip_pinned'] != b['tip_pinned'] or abs(a['scale'] - b['scale']) > 1e-12:
        return False
    if (a['tip'] is None) != (b['tip'] is None):
        return False
    if a['tip'] is None:
        return True
    return all(abs(u - v) <= 1e-12 for u, v in zip(a['tip'], b['tip']))


def _hist_apply(art, st):
    """Вернуть объекту состояние st из истории (undo/redo)."""
    if st.get('kind') == 'inset':
        if st.get('bounds') is not None:
            try:
                _apply_inset_bounds(art, st['bounds'])
            except Exception as exc:
                # undo/redo — мягкая деградация: состояние объекта не
                # вернулось, но редактор продолжает работать.
                print(f"[pycasso] Не удалось восстановить врезку "
                      f"(undo/redo): {exc}")
        return
    pos, tip, pinned, scale = st['pos'], st['tip'], st['tip_pinned'], st['scale']
    try:
        art.set_position((float(pos[0]), float(pos[1])))
    except Exception:
        pass
    if tip is not None and getattr(art, 'arrow_patch', None) is not None:
        try:
            art.xy = (float(tip[0]), float(tip[1]))
            art._pycasso_tip_pinned = pinned
        except Exception:
            pass
    art._pycasso_scale = scale
    # Размер — по правилу json: базовый fontsize вызова × коэффициент
    # (без клампов — как при восстановлении из json; в историю
    # коэффициенты попадают только от реально применившихся правок).
    base_fs = getattr(art, '_pycasso_base_fontsize', None)
    if base_fs is not None:
        try:
            art.set_fontsize(float(base_fs) * scale)
        except Exception:
            pass


def _history_refresh():
    """После undo/redo: синхронизировать рамки выделения с новыми
    положениями объектов (подписей и врезок) и перерисовать фигуры."""
    for f in _editable_figs():
        c = getattr(f, '_pycasso_selection', None)
        if c is not None:
            try:
                c._sync_all()
                c._refresh_frames()
            except Exception:
                pass
        try:
            f.canvas.draw_idle()
        except Exception:
            pass


class _EditorHistory:
    """Стек undo/redo на одну сессию редактора (весь стек, не один шаг).

    Действие — список [(артист, состояние_до, состояние_после)]: отмена
    мультивыделения откатывается как ОДНО действие.
    """

    def __init__(self):
        self.undo_stack = []
        self.redo_stack = []

    def reset(self):
        """Новая сессия редактора: история не переживает закрытие окна."""
        self.undo_stack = []
        self.redo_stack = []

    def push(self, before_entries):
        """Записать завершившуюся операцию. before_entries — список
        (артист, состояние_до). Действие попадает в историю, только если
        хоть одно состояние реально изменилось (клик без движения — не
        действие). Новое действие отрезает redo-стек."""
        action = []
        for art, before in before_entries:
            after = _hist_state(art)
            if not _hist_equal(before, after):
                action.append((art, before, after))
        if not action:
            return False
        self.undo_stack.append(action)
        self.redo_stack = []
        return True

    def undo(self):
        if not self.undo_stack:
            return False
        action = self.undo_stack.pop()
        for art, before, _after in action:
            _hist_apply(art, before)
        self.redo_stack.append(action)
        _history_refresh()
        return True

    def redo(self):
        if not self.redo_stack:
            return False
        action = self.redo_stack.pop()
        for art, _before, after in action:
            _hist_apply(art, after)
        self.undo_stack.append(action)
        _history_refresh()
        return True


_editor_history = _EditorHistory()


class _SelectionModel:
    """Чистая модель выделения/перемещения/пропорционального масштабирования.

    Перенос прототипного makeScene. Геометрия объекта — dict
    {'x','y','w','h','px','py'} в пикселях канваса, где (px, py) — позиция
    артиста (точка get_position, переведённая в display). Все методы
    оперируют только числами; связь с артистами — задача контроллера.
    """

    def __init__(self):
        self.objects = {}    # oid -> геометрия
        self.order = []      # oid в z-порядке (последний — верхний)
        self.selection = []  # oid в порядке выделения
        self.mode = 'idle'   # idle | moving | scaling | inset-resize
        self.drag_start = None        # {'x','y'} точка нажатия
        self.move_snapshot = None     # {'items': {oid: {'px','py'}}}
        self.scale_snapshot = None
        self.inset_snapshot = None    # свободный ресайз одной врезки
        self.last = None              # последнее событие модели

    def set_geometry(self, oid, x, y, w, h, px, py, kind='text',
                     min_w=None, min_h=None):
        self.objects[oid] = {
            'x': x, 'y': y, 'w': w, 'h': h, 'px': px, 'py': py,
            'kind': kind,
            # Минимум размера в пикселях: у подписей — _SEL_MIN_SIZE, у
            # врезок — 5% родительских осей (тикет inset-axes 03). Модель
            # остаётся чистой арифметикой — значения передаёт контроллер.
            'min_w': _SEL_MIN_SIZE if min_w is None else min_w,
            'min_h': _SEL_MIN_SIZE if min_h is None else min_h,
        }
        if oid not in self.order:
            self.order.append(oid)

    @staticmethod
    def _corners(o):
        x2, y2 = o['x'] + o['w'], o['y'] + o['h']
        return {'nw': (o['x'], o['y']), 'ne': (x2, o['y']),
                'sw': (o['x'], y2), 'se': (x2, y2)}

    # потянутый угол -> его противоположный (неподвижный) угол
    _OPPOSITE = {'nw': 'se', 'ne': 'sw', 'sw': 'ne', 'se': 'nw'}

    def group_bbox(self, ids):
        objs = [self.objects[i] for i in ids]
        x1 = min(o['x'] for o in objs)
        y1 = min(o['y'] for o in objs)
        x2 = max(o['x'] + o['w'] for o in objs)
        y2 = max(o['y'] + o['h'] for o in objs)
        return {'x': x1, 'y': y1, 'w': x2 - x1, 'h': y2 - y1}

    def hit_object(self, px, py, kind=None):
        """Верхний по z объект, чей bbox содержит точку, или None.

        kind ограничивает поиск типом объекта ('text' | 'inset'): врезки
        лежат в модели после подписей, и без фильтра клик по подписи,
        накрытой врезкой, не находил бы подпись.
        """
        for oid in reversed(self.order):
            o = self.objects[oid]
            if kind is not None and o.get('kind', 'text') != kind:
                continue
            if o['x'] <= px <= o['x'] + o['w'] and o['y'] <= py <= o['y'] + o['h']:
                return oid
        return None

    def handle_at(self, px, py):
        """(oid, corner) углового маркера ЛЮБОГО выделенного объекта.

        Маркеры рисуются в углах РАМКИ (bbox + выступ _SEL_PAD), поэтому
        и захват считается от тех же точек — за нарисованный квадрат
        можно потянуть ровно там, где он нарисован. Маркеры есть и у
        подписей, и у врезок (тикет inset-axes 03): одиночная врезка
        масштабируется свободно, остальные случаи — групповым
        пропорциональным коэффициентом.
        """
        for oid in self.selection:
            o = self.objects[oid]
            for name, (cx, cy) in self._corners(self._padded(o)).items():
                if ((px - cx) ** 2 + (py - cy) ** 2) <= _SEL_HANDLE_GRAB ** 2:
                    return (oid, name)
        return None

    @classmethod
    def _padded(cls, o):
        return {'x': o['x'] - _SEL_PAD, 'y': o['y'] - _SEL_PAD,
                'w': o['w'] + 2 * _SEL_PAD, 'h': o['h'] + 2 * _SEL_PAD,
                'px': o['px'], 'py': o['py']}

    def pointer_down(self, px, py, ctrl, hit=None):
        """Обработка нажатия. hit — уже найденный объект (oid) или None:
        контроллер передаёт его, когда приоритет попадания решён заранее
        (подпись внутри врезки должна выделиться, хотя врезка лежит в
        модели выше)."""
        if hit is None:
            hit = self.hit_object(px, py)
        if hit is None:
            # клик по пустому месту — снять выделение
            self.selection = []
            self.mode = 'idle'
            self.last = {'what': 'deselect'}
            return
        if ctrl:
            # Ctrl+клик переключает объект в выделении
            if hit in self.selection:
                self.selection.remove(hit)
            else:
                self.selection.append(hit)
            self.last = {'what': 'ctrl-toggle', 'id': hit}
        elif hit not in self.selection:
            self.selection = [hit]
            self.last = {'what': 'select', 'id': hit}
        else:
            self.last = {'what': 'already-selected', 'id': hit}
        # возможное перемещение станет фактическим после порога 3 px
        self.drag_start = {'x': px, 'y': py}
        self.mode = 'idle'

    def begin_move_if_needed(self, px, py):
        if (self.drag_start is not None and self.mode == 'idle'
                and self.selection
                and ((px - self.drag_start['x']) ** 2
                     + (py - self.drag_start['y']) ** 2)
                > _SEL_DRAG_THRESHOLD ** 2):
            self.mode = 'moving'
            self.move_snapshot = {
                'items': {oid: {'px': self.objects[oid]['px'],
                                'py': self.objects[oid]['py']}
                          for oid in self.selection},
            }
            self.last = {'what': 'begin-move'}
            return True
        return False

    def pointer_move(self, px, py):
        if not self.selection:
            return
        if self.mode == 'moving':
            dx = px - self.drag_start['x']
            dy = py - self.drag_start['y']
            for oid, s in self.move_snapshot['items'].items():
                o = self.objects[oid]
                o['px'] = s['px'] + dx
                o['py'] = s['py'] + dy
            self.last = {'what': 'move', 'dx': dx, 'dy': dy}
        elif self.mode == 'scaling':
            snap = self.scale_snapshot
            bx, by = snap['group_anchor']['x'], snap['group_anchor']['y']
            sx0 = snap['start']['x'] - bx
            sy0 = snap['start']['y'] - by
            # один общий коэффициент для всех — от общей рамки группы
            f = 1.0
            if abs(sx0) > 1e-6 and abs(sy0) > 1e-6:
                fx = (px - bx) / sx0
                fy = (py - by) / sy0
                f = max(abs(fx), abs(fy))  # через центр не переворачиваем
            # минимальный размер каждого объекта (не переворачиваем и не
            # сжимаем меньше MIN_SIZE ни по одной стороне ни у одного)
            f = max(f, max(snap['f_min'], 0.05))
            # каждый объект тянется от СВОЕГО неподвижного угла — позиция
            # сохраняется, меняются только размеры (позиция артиста
            # масштабируется тем же коэффициентом от того же якоря)
            for oid, s in snap['items'].items():
                o = self.objects[oid]
                o['x'] = s['anchor'][0] + (s['x'] - s['anchor'][0]) * f
                o['y'] = s['anchor'][1] + (s['y'] - s['anchor'][1]) * f
                o['w'] = max(s.get('min_w', _SEL_MIN_SIZE), s['w'] * f)
                o['h'] = max(s.get('min_h', _SEL_MIN_SIZE), s['h'] * f)
                o['px'] = s['anchor'][0] + (s['px'] - s['anchor'][0]) * f
                o['py'] = s['anchor'][1] + (s['py'] - s['anchor'][1]) * f
            self.last = {'what': 'scale', 'factor': f}
        elif self.mode == 'inset-resize':
            # Свободный ресайз ОДНОЙ врезки: тянутый угол следует за
            # курсором, противоположный неподвижен, ширина и высота
            # меняются независимо. Shift — один общий коэффициент
            # f = max(fx, fy, f_min), как у подписей; переворот запрещён —
            # при пересечении якоря сторона упирается в минимум.
            #
            # Работаем дельтой от точки нажатия, а не абсолютной позицией
            # курсора: маркер нарисован в углу РАМКИ (+_SEL_PAD за bbox),
            # и абсолютная привязка дала бы скачок на _SEL_PAD в первом же
            # motion.
            snap = self.inset_snapshot
            o = self.objects[snap['oid']]
            x0, y0, w0, h0 = snap['rect']
            ax, ay = snap['anchor']
            start_x, start_y = snap['start']
            dx = px - start_x
            dy = py - start_y
            # 'e'/'w' — правая/левая сторона, 's'/'n' — верхняя/нижняя по
            # display-y (у модели, как и у bbox, 'n' — меньший y).
            w_raw = (w0 + dx) if ('e' in snap['corner']) else (w0 - dx)
            h_raw = (h0 + dy) if ('s' in snap['corner']) else (h0 - dy)
            if snap['proportional']:
                # Отрицательную сторону НЕ берём по модулю: иначе, переведя
                # курсор за неподвижный угол, врезка «перескочила» бы на
                # другую сторону и начала расти — это и есть переворот,
                # запрещённый тикетом. Пересечённая сторона считается
                # нулевой и упирается в минимум через f_min.
                fx = (w_raw / w0) if (w_raw > 0 and w0 > 1e-6) else 0.0
                fy = (h_raw / h0) if (h_raw > 0 and h0 > 1e-6) else 0.0
                # минимум по каждой стороне — через общий коэффициент,
                # иначе пропорции ломались бы на границе 5% осей. Базовая
                # доля текущего размера (_SEL_MIN_SCALE) сюда НЕ входит:
                # у врезки минимум задан в долях родительских осей, а не
                # в процентах от её же текущего размера.
                f_min = 0.0
                if w0 > 1e-6:
                    f_min = max(f_min, snap['min_w'] / w0)
                if h0 > 1e-6:
                    f_min = max(f_min, snap['min_h'] / h0)
                f = max(fx, fy, f_min)
                w, h = w0 * f, h0 * f
            else:
                w, h = max(w_raw, snap['min_w']), max(h_raw, snap['min_h'])
            o['w'], o['h'] = w, h
            # неподвижен угол, противоположный тянемому
            o['x'] = ax if ('e' in snap['corner']) else ax - w
            o['y'] = (ay - h) if ('n' in snap['corner']) else ay
            o['px'], o['py'] = o['x'], o['y']
            self.last = {'what': 'inset-resize'}

    def begin_scale(self, target_oid, corner, px, py):
        # масштабируются ВСЕ выделенные одним коэффициентом, каждый —
        # на месте: его собственный противоположный угол остаётся
        # неподвижным
        b = self.group_bbox(self.selection)
        b_opposite = self._corners(b)[self._OPPOSITE[corner]]
        group_anchor = {'x': b_opposite[0], 'y': b_opposite[1]}
        items = {}
        f_min = 0.0
        has_inset = False
        for oid in self.selection:
            o = self.objects[oid]
            has_inset = has_inset or o.get('kind') == 'inset'
            anchor = self._corners(o)[self._OPPOSITE[corner]]
            min_w = o.get('min_w', _SEL_MIN_SIZE)
            min_h = o.get('min_h', _SEL_MIN_SIZE)
            if o['w'] > 1e-6:
                f_min = max(f_min, min_w / o['w'])
            if o['h'] > 1e-6:
                f_min = max(f_min, min_h / o['h'])
            items[oid] = {'x': o['x'], 'y': o['y'], 'w': o['w'], 'h': o['h'],
                          'px': o['px'], 'py': o['py'], 'anchor': anchor,
                          'min_w': min_w, 'min_h': min_h}
        if not has_inset:
            # Прежний запас для подписей: не сжимать меньше 5% текущего
            # размера даже если 18 px по метрикам ещё не достигнуты. Для
            # врезок он не применяется — их минимум считается от осей,
            # иначе врезка шире осей не смогла бы дойти до 5% осей.
            f_min = max(f_min, _SEL_MIN_SCALE)
        self.mode = 'scaling'
        self.scale_snapshot = {'corner': corner,
                               'group_anchor': group_anchor,
                               'start': {'x': px, 'y': py},
                               'f_min': f_min,
                               'items': items}
        self.last = {'what': 'begin-scale', 'from': target_oid, 'corner': corner}

    def begin_inset_resize(self, oid, corner, px, py, proportional=False):
        """Свободный ресайз ОДНОЙ врезки за угловой маркер.

        В отличие от группового масштабирования подписей, тянется сам
        угол: ширина и высота меняются независимо, неподвижен
        противоположный угол. proportional=True (Shift) сохраняет
        исходное соотношение сторон одним коэффициентом
        f = max(fx, fy, f_min); при пересечении якоря сторона считается
        нулевой и размер упирается в минимум (5% родительских осей по
        каждой стороне — min_w/min_h приходят из контроллера в пикселях).
        """
        o = self.objects[oid]
        self.mode = 'inset-resize'
        self.inset_snapshot = {
            'oid': oid,
            'corner': corner,
            'anchor': self._corners(o)[self._OPPOSITE[corner]],
            'rect': (o['x'], o['y'], o['w'], o['h']),
            'start': (float(px), float(py)),
            'min_w': o.get('min_w', _SEL_MIN_SIZE),
            'min_h': o.get('min_h', _SEL_MIN_SIZE),
            'proportional': bool(proportional),
        }
        self.last = {'what': 'begin-inset-resize', 'id': oid,
                     'corner': corner,
                     'proportional': bool(proportional)}

    def pointer_up(self):
        if self.mode != 'idle':
            self.last = {'what': 'end-' + self.mode}
        self.mode = 'idle'
        self.drag_start = None
        self.move_snapshot = None
        self.scale_snapshot = None
        self.inset_snapshot = None


class _SelectionController:
    """Связывает _SelectionModel с артистами одной фигуры и рисует рамки.

    Подписывается на canvas раньше _Draggable (см. порядок создания в
    _run_bare_editor / _enable_drag_and_save), поэтому на одно нажатие
    первым решает: маркер (масштабирование), объект (выделение и,
    при мультивыделении, совместное перемещение), пустое место (сброс)
    или одиночный drag — тогда _selection_suppress сбрасывается и
    обычный _Draggable работает как раньше.
    """

    def __init__(self, fig):
        import matplotlib.transforms as _mtrans
        from matplotlib.patches import Rectangle as _Rect
        self._mtrans = _mtrans
        self._Rect = _Rect
        self.fig = fig
        self.model = _SelectionModel()
        self.arts = {}   # oid -> артист (подписи/аннотации)
        # Врезки — отдельная группа oid ПОСЛЕ подписей: прежние числовые
        # идентификаторы подписей не меняются (тикет inset-axes 02).
        self.insets = {} # oid -> Axes врезки
        self.frames = {} # oid -> {'rect': patch, 'handles': {corner: patch}}
        self._scale_f_prev = 1.0
        # Снимок «до» для истории (undo/redo) операций, которыми владеет
        # контроллер (масштабирование, групповое и одиночное перемещение
        # врезки).
        self._hist_before = None
        # Видели ли в текущем drag'е motion с непустым event.buttons —
        # признак, что бэкенд сообщает состояние кнопок и пустой набор
        # означает «кнопку отпустили» (потерянный button_release).
        self._drag_buttons_seen = False
        # метка для тестов (и для очистки рамок из fig.artists)
        self._pycasso_frame_tag = '_pycasso_selection'

        arts = self._editable()
        for oid, art in enumerate(arts):
            self.arts[oid] = art
        for i, axins in enumerate(self._editable_insets()):
            self.insets[len(arts) + i] = axins
        self._sync_all()
        setattr(fig, '_pycasso_selection', self)

        canvas = fig.canvas
        # Подписки храним парами (canvas, cid) — правило §7.10 AGENTS.md
        # (не голый cid). НАМЕРЕННО не через _connect_once: атрибут-метка
        # на фигуре пережил бы сессию и заблокировал бы повторный
        # interactive() в том же процессе (новому контроллеру нужны СВОИ
        # подписки). Во всех ветках редактора контроллер создаётся уже на
        # финальном canvas (переносы бэкендов происходят до его создания),
        # а disconnect() снимает подписки при закрытии окна.
        self.cids = [(canvas,
                      canvas.mpl_connect('button_press_event', self._on_press)),
                     (canvas,
                      canvas.mpl_connect('motion_notify_event', self._on_motion)),
                     (canvas,
                      canvas.mpl_connect('button_release_event', self._on_release)),
                     (canvas,
                      canvas.mpl_connect('draw_event', self._on_draw))]

    # ------ связь артисты <-> модель ------

    def _editable(self):
        return [ann for ann, _k in _state['annotations']
                if getattr(ann, 'figure', None) is self.fig]

    def _editable_insets(self):
        """Редактируемые врезки этой фигуры в порядке создания.

        Врезки с явным чужим transform (_pycasso_editable=False) сюда не
        попадают: их прямоугольник задан в чужих координатах, смещения в
        них не определены (тикет inset-axes 01).
        """
        return [ax for ax in _state['insets']
                if getattr(ax, '_pycasso_editable', False)
                and getattr(ax, 'figure', None) is self.fig]

    def _art_of(self, oid):
        """Объект модели по oid: подпись/аннотация или оси врезки."""
        if oid in self.insets:
            return self.insets[oid]
        return self.arts.get(oid)

    def _text_bbox(self, art, renderer):
        # У Annotation.get_window_extent bbox объединяет текст и стрелку:
        # для рамки выделения нужен чистый bbox текста.
        if isinstance(art, Annotation):
            return Text.get_window_extent(art, renderer)
        return art.get_window_extent(renderer)

    def _pos_px(self, art):
        try:
            x, y = art.get_transform().transform(art.get_position())
            return float(x), float(y)
        except Exception:
            return None

    def _inset_rect_px(self, axins):
        """(x, y, w, h) ЗАДАННОГО прямоугольника врезки в пикселях канваса.

        Считается из _pycasso_bounds (доли РОДИТЕЛЬСКИХ осей) через
        parent.transAxes, а не из axins.get_window_extent()/get_transform():
        get_window_extent — только видимая область осей, при aspect='equal'
        она меньше заданного прямоугольника, а get_transform у осей —
        IdentityTransform. Позиция — левый нижний угол прямоугольника.
        """
        parent = axins._pycasso_parent
        b = [float(v) for v in axins._pycasso_bounds]
        tr = parent.transAxes
        x0, y0 = tr.transform((b[0], b[1]))
        x1, y1 = tr.transform((b[0] + b[2], b[1] + b[3]))
        return (float(min(x0, x1)), float(min(y0, y1)),
                float(abs(x1 - x0)), float(abs(y1 - y0)))

    def _bbox_px(self, oid, renderer):
        """bbox объекта модели в пикселях канваса (рамка рисуется по нему)."""
        if oid in self.insets:
            return self._inset_rect_px(self.insets[oid])
        art = self.arts.get(oid)
        if art is None:
            return None
        bb = self._text_bbox(art, renderer)
        return (float(bb.x0), float(bb.y0),
                float(bb.width), float(bb.height))

    def _sync_all(self):
        try:
            renderer = self.fig.canvas.get_renderer()
        except Exception:
            renderer = None
        for oid, art in self.arts.items():
            try:
                bb = self._text_bbox(art, renderer)
                pp = self._pos_px(art)
                if pp is None:
                    continue
                self.model.set_geometry(oid, bb.x0, bb.y0,
                                        bb.width, bb.height, pp[0], pp[1])
            except Exception:
                continue
        for oid, axins in self.insets.items():
            try:
                bb = self._inset_rect_px(axins)
                # Минимум 5% родительских осей (тикет inset-axes 03) — в
                # пикселях канваса: оси могут быть не квадратными, поэтому
                # по каждой стороне свой минимум.
                ax_w, ax_h = self._axes_px(axins._pycasso_parent)
                self.model.set_geometry(
                    oid, bb[0], bb[1], bb[2], bb[3], bb[0], bb[1],
                    kind='inset',
                    min_w=_INSET_MIN_SIZE * ax_w,
                    min_h=_INSET_MIN_SIZE * ax_h)
            except Exception:
                continue

    def _axes_px(self, ax):
        """Размер осей на канвасе в пикселях: (ширина, высота)."""
        x0, y0 = ax.transAxes.transform((0.0, 0.0))
        x1, y1 = ax.transAxes.transform((1.0, 1.0))
        return float(abs(x1 - x0)), float(abs(y1 - y0))

    def _set_pos_px(self, art, target_px):
        """Пиксели канваса -> позиция артиста через ЕГО обратную
        трансформацию (то же правило, что в _Draggable: корректно для
        data-координат, transAxes и любых координат вызова)."""
        try:
            inv = art.get_transform().inverted()
            x, y = inv.transform((float(target_px[0]), float(target_px[1])))
            art.set_position((float(x), float(y)))
            return True
        except Exception:
            return False

    # ------ события canvas ------

    @staticmethod
    def _is_ctrl(event):
        key = getattr(event, 'key', None)
        return bool(key) and 'control' in str(key)

    @staticmethod
    def _is_shift(event):
        """Shift в событии мыши.

        В matplotlib >= 3.10 у MouseEvent есть ``modifiers`` — frozenset
        реально зажатых модификаторов; на старых версиях остаётся
        ``key`` (последнее клавиатурное событие).
        """
        mods = getattr(event, 'modifiers', None)
        if mods:
            if isinstance(mods, str):
                return 'shift' in mods.lower()
            return any(str(m).lower() == 'shift' for m in mods)
        key = getattr(event, 'key', None)
        return bool(key) and 'shift' in str(key).lower()

    def _tip_priority(self, oid, event):
        """Клик у острия стрелки выделенного объекта: пусть его обработает
        _Draggable (перетаскивание кончика важнее рамки выделения)."""
        art = self.arts.get(oid)
        if getattr(art, 'arrow_patch', None) is None:
            return False
        try:
            renderer = self.fig.canvas.get_renderer()
            tip = art._get_position_xy(renderer)
        except Exception:
            return False
        if tip is None:
            return False
        grab = _Draggable.TIP_GRAB_PX ** 2
        return ((event.x - tip[0]) ** 2 + (event.y - tip[1]) ** 2) <= grab

    def _inset_at(self, px, py):
        """oid верхней врезки под точкой (px, py) или None.

        Порядок — по zorder, при равенстве — по порядку ОТРИСОВКИ:
        фигуры в ``fig.axes``, затем дочерние оси каждой фигуры
        (``child_axes``; ``ax.inset_axes`` добавляет врезку именно туда,
        поэтому в ``fig.axes`` её нет). Позже добавленная врезка
        рисуется сверху и получает клик. Реестр (`self.insets`) для этого
        не годится: порядок регистрации не меняется при remove/re-add.
        """
        order = {}

        def walk(ax):
            order.setdefault(id(ax), len(order))
            for ch in getattr(ax, 'child_axes', ()):
                walk(ch)

        for ax in getattr(self.fig, 'axes', ()):
            walk(ax)
        best, best_key = None, None
        for oid, axins in self.insets.items():
            try:
                x, y, w, h = self._inset_rect_px(axins)
            except Exception:
                continue
            if not (x <= px <= x + w and y <= py <= y + h):
                continue
            try:
                z = float(axins.get_zorder())
            except Exception:
                z = 0.0
            key = (z, order.get(id(axins), -1))
            if best is None or key > best_key:
                best, best_key = oid, key
        return best

    def _tip_annotation_at(self, px, py, axins):
        """oid аннотации СО ВРЕЗКИ, чей кончик ближе TIP_GRAB_PX к точке.

        Нужен до выбора врезки: клик по острию стрелки, созданной на осях
        врезки, — это работа подписи (`_Draggable`), а не перенос врезки
        (тикет inset-axes 02, критерий «острие важнее врезки»).
        """
        grab = _Draggable.TIP_GRAB_PX ** 2
        best, best_d = None, None
        for oid, art in self.arts.items():
            if self._annotation_inset_axes(oid) is not axins:
                continue
            if getattr(art, 'arrow_patch', None) is None:
                continue
            try:
                renderer = self.fig.canvas.get_renderer()
                tip = art._get_position_xy(renderer)
            except Exception:
                continue
            if tip is None:
                continue
            d = (px - tip[0]) ** 2 + (py - tip[1]) ** 2
            if d <= grab and (best_d is None or d < best_d):
                best, best_d = oid, d
        return best

    def _annotation_inset_axes(self, oid):
        """Оси врезки, на которых создана подпись oid, или None."""
        art = self.arts.get(oid)
        axes = getattr(art, 'axes', None) if art is not None else None
        return axes if getattr(axes, '_pycasso_inset', False) else None

    def _selection_has_inset(self):
        return any(oid in self.insets for oid in self.model.selection)

    def _select_inset(self, oid, px, py, ctrl=False):
        """Выделение врезки; Ctrl+клик добавляет/убирает её из выделения
        наравне с подписями (тикет inset-axes 03)."""
        # Выделение/подготовку переноса делает модель — не дублируем её
        # состояние вручную.
        self.model.pointer_down(px, py, ctrl, hit=oid)
        # Перемещение врезки ведёт контроллер, а не _Draggable. Если
        # Ctrl+клик оставил в выделении одну подпись — обычный drag
        # подписи не подавляем.
        _selection_suppress[0] = (self._selection_has_inset()
                                  or len(self.model.selection) > 1)
        self._hist_snapshot()

    def _press_text(self, hit, event):
        """Нажатие по подписи: кончик стрелки отдаётся _Draggable, иначе
        выделение и подготовку переноса делает модель.

        True — событие обработано контроллером; False — его должен
        получить _Draggable (захват кончика важнее рамки).
        """
        if hit is not None and self._tip_priority(hit, event):
            return False
        self.model.pointer_down(event.x, event.y,
                                self._is_ctrl(event), hit=hit)
        # при мультивыделении перемещение — задача контроллера;
        # одиночный drag оставляем обычному _Draggable
        _selection_suppress[0] = len(self.model.selection) > 1
        if _selection_suppress[0]:
            self._hist_snapshot()  # групповое перемещение — тоже действие
        return True

    def _hist_snapshot(self):
        """Снимок «до» для выделенных объектов (история undo/redo)."""
        self._hist_before = []
        for oid in self.model.selection:
            obj = self._art_of(oid)
            if obj is not None:
                self._hist_before.append((obj, _hist_state(obj)))

    def _on_press(self, event):
        if event.x is None or event.y is None or event.button != 1:
            return
        if self.model.mode != 'idle':
            # Предыдущий drag не завершился (потерянный release): сначала
            # фиксируем его в истории, потом начинаем новое нажатие.
            self._finish_drag()
        self._hist_before = None
        self._drag_buttons_seen = False
        self._sync_all()
        h = self.model.handle_at(event.x, event.y)
        if h is not None:
            oid_h, corner = h
            if oid_h in self.insets and self.model.selection == [oid_h]:
                # Одиночная врезка: свободный ресайз (Shift — с сохранением
                # пропорций), тянется сам угол (тикет inset-axes 03).
                self.model.begin_inset_resize(
                    oid_h, corner, event.x, event.y,
                    proportional=self._is_shift(event))
            else:
                # Подписи (и группы) — прежний пропорциональный масштаб от
                # общей рамки; врезка в группе масштабируется тем же
                # коэффициентом (тикет inset-axes 03).
                self.model.begin_scale(oid_h, corner, event.x, event.y)
            self._scale_f_prev = 1.0
            self._hist_snapshot()  # масштабирование — действие контроллера
            _selection_suppress[0] = True
        else:
            hit = self.model.hit_object(event.x, event.y, kind='text')
            inset_hit = self._inset_at(event.x, event.y)
            tip_hit = (self._tip_annotation_at(
                event.x, event.y, self.insets[inset_hit])
                if hit is None and inset_hit is not None else None)
            if tip_hit is not None:
                # острие стрелки на осях врезки важнее самой врезки: отдаём
                # нажатие механизму подписей (иначе _select_inset подавит
                # _Draggable и поедет врезка, а не кончик)
                hit = tip_hit
            # Приоритет попадания (тикет inset-axes 02): подписи и
            # аннотации, созданные НА осях врезки, обрабатываются обычным
            # механизмом подписей; затем — врезки (верхняя); затем —
            # подписи других осей. Так клик по подписи внутри врезки не
            # перехватывается рамкой, а клик по пустому месту врезки не
            # уходит подписи, лежащей под ней на родительских осях.
            text_inset = (self._annotation_inset_axes(hit)
                          if hit is not None else None)
            text_priority = text_inset is not None and (
                inset_hit is None or self.insets.get(inset_hit) is text_inset)
            if text_priority:
                handled = self._press_text(hit, event)
            elif inset_hit is not None:
                self._select_inset(inset_hit, event.x, event.y,
                                   self._is_ctrl(event))
                handled = True
            else:
                handled = self._press_text(hit, event)
            if not handled:
                # кончик стрелки — забирает _Draggable
                self._refresh_frames()
                return
        self._refresh_frames()
        self.fig.canvas.draw_idle()

    def _on_motion(self, event):
        if event.x is None or event.y is None:
            return
        m = self.model
        # event.buttons у motion-события — набор реально нажатых кнопок.
        # Синтетика и бэкенды без этой информации присылают пустой frozenset,
        # поэтому пустой набор считается «кнопку отпустили» только после
        # того, как в этом drag'е уже видели непустой (реальный GUI).
        buttons = getattr(event, 'buttons', None)
        if buttons:
            self._drag_buttons_seen = True
        elif m.mode != 'idle' and self._drag_buttons_seen:
            # Кнопку отпустили вне канваса и button_release_event не дошёл.
            # Завершаем действие, НЕ применяя эту дельту (иначе объект
            # прыгнет в точку возврата курсора).
            self._finish_drag()
            return
        if m.mode == 'scaling':
            m.pointer_move(event.x, event.y)
            if m.last and m.last.get('what') == 'scale':
                self._apply_scale(m.last['factor'])
            self._refresh_frames()
            self.fig.canvas.draw_idle()
            return
        if m.mode == 'inset-resize':
            m.pointer_move(event.x, event.y)
            snap = m.inset_snapshot
            if snap is not None:
                self._apply_inset_rect(snap['oid'])
            self._refresh_frames()
            self.fig.canvas.draw_idle()
            return
        if m.mode == 'moving':
            m.pointer_move(event.x, event.y)
            self._apply_move()
            self._refresh_frames()
            self.fig.canvas.draw_idle()
            return
        # начало перемещения: врезку контроллер тянет всегда (у _Draggable
        # нет позиции осей), подписи — только при мультивыделении
        # (одиночный drag делает _Draggable); без выделения делать нечего.
        # Сразу применяем и первую дельту: события motion могут приходить
        # поштучно.
        if (m.selection and (self._selection_has_inset() or len(m.selection) > 1)
                and m.begin_move_if_needed(event.x, event.y)):
            m.pointer_move(event.x, event.y)
            self._apply_move()
            self._refresh_frames()
            self.fig.canvas.draw_idle()

    def _finish_drag(self):
        """Завершает перенос/масштабирование: снимает режим модели, пишет
        одно действие в историю undo/redo и отпускает _Draggable.

        Нужен и при обычном button_release, и когда release не дошёл:
        если кнопку отпустили вне канваса/окна, GUI может не прислать
        button_release_event, а следующие motion-события приходят уже с
        пустым event.buttons. Тогда без принудительного завершения объект
        «прилипает» к курсору (жалоба: врезка едет за мышью и после
        отпускания, клик её не отпускает)."""
        # pointer_up вызывается ВСЕГДА: после простого клика без движения
        # mode остаётся 'idle', но drag_start уже записан press'ом — если
        # его не снять, следующее движение мыши (без кнопки) начнёт
        # «фантомный» перенос, врезка уедет за курсором и будет ловить
        # все последующие клики (жалоба: выделение не снимается).
        was_active = self.model.mode != 'idle'
        self.model.pointer_up()
        if was_active:
            self._sync_all()
            self._refresh_frames()
            self.fig.canvas.draw_idle()
        self._drag_buttons_seen = False
        # Завершилась операция контроллера (масштаб/групповое перемещение):
        # одно действие в историю undo/redo (мультивыделение — одно действие).
        if self._hist_before is not None:
            _editor_history.push(self._hist_before)
            self._hist_before = None
        _selection_suppress[0] = False

    def _on_release(self, event):
        self._finish_drag()

    def _on_draw(self, event):
        # Рамки следуют за bbox артистов даже когда их двигал обычный
        # _Draggable (одиночный drag). Только переносим патчи — без
        # повторного draw из обработчика draw.
        self._refresh_frames(sync_from_artists=True)

    # ------ применение результатов модели ------

    def _apply_move(self):
        dx = self.model.last.get('dx', 0.0)
        dy = self.model.last.get('dy', 0.0)
        for oid, s in self.model.move_snapshot['items'].items():
            obj = self._art_of(oid)
            if obj is None:
                continue
            if oid in self.insets:
                self._move_inset_px(obj, s['px'] + dx, s['py'] + dy)
            else:
                self._set_pos_px(obj, (s['px'] + dx, s['py'] + dy))

    def _move_inset_px(self, axins, x_px, y_px):
        """Перенос врезки: левый нижний угол в пикселях -> доли
        родительских осей; прямоугольник применяется сразу, при переносе
        размер (w/h) не меняется — его меняют угловые маркеры (§20)."""
        try:
            parent = axins._pycasso_parent
            fx, fy = parent.transAxes.inverted().transform(
                (float(x_px), float(y_px)))
            b = axins._pycasso_bounds
            _apply_inset_bounds(axins, (fx, fy, b[2], b[3]))
            return True
        except Exception as exc:
            # motion приходит на каждый пиксель — предупреждаем один раз,
            # чтобы не залить консоль; редактор продолжает работать.
            if not getattr(self, '_inset_move_warned', False):
                self._inset_move_warned = True
                print(f"[pycasso] Не удалось переместить врезку: {exc}")
            return False

    def _apply_scale(self, f):
        ratio = f / self._scale_f_prev
        self._scale_f_prev = f
        snap = self.model.scale_snapshot or {}
        for oid in self.model.selection:
            o = self.model.objects.get(oid)
            if o is None:
                continue
            if oid in self.insets:
                # Врезка в группе масштабируется ТЕМ ЖЕ коэффициентом:
                # модель уже пересчитала её прямоугольник вокруг её
                # собственного противоположного угла (тикет inset-axes 03).
                self._apply_inset_rect(oid)
                continue
            art = self.arts.get(oid)
            if art is None:
                continue
            self._set_pos_px(art, (o['px'], o['py']))
            try:
                fs = art.get_fontsize() * ratio
                if fs >= 1.0:
                    art.set_fontsize(fs)
                    # Накопленный коэффициент относительно базы (fontsize
                    # вызова): сохраняется в json как 'scale' — см.
                    # _save_positions. Копим ТОЛЬКО если fontsize реально
                    # применился (не придавлен клампом минимума), иначе в
                    # json попал бы масштаб, которого нет на рендере.
                    art._pycasso_scale = getattr(art, '_pycasso_scale', 1.0) * ratio
            except Exception:
                pass
            # Точная фиксация противоположного угла: bbox текста при
            # смене fontsize растёт вокруг базовой линии (метрики шрифта
            # масштабируются не идеально пропорционально), поэтому после
            # масштабирования дотягиваем позицию на дельту между
            # желаемым и фактическим углом рамки.
            s = snap.get('items', {}).get(oid)
            corner = snap.get('corner')
            if s is None or corner is None:
                continue
            try:
                renderer = self.fig.canvas.get_renderer()
                bb = self._text_bbox(art, renderer)
                rect = {'x': bb.x0, 'y': bb.y0, 'w': bb.width, 'h': bb.height}
                actual = self.model._corners(rect)[self.model._OPPOSITE[corner]]
                dx = s['anchor'][0] - actual[0]
                dy = s['anchor'][1] - actual[1]
                if abs(dx) > 0.05 or abs(dy) > 0.05:
                    x, y = art.get_transform().transform(art.get_position())
                    self._set_pos_px(art, (x + dx, y + dy))
            except Exception:
                pass

    def _apply_inset_rect(self, oid):
        """Применить прямоугольник врезки из модели (пиксели) к живым осям.

        Модель хранит геометрию в пикселях канваса; в доли РОДИТЕЛЬСКИХ
        осей её переводит обратная трансформация parent.transAxes — тот же
        приём, что у переноса. Минимум 0.05 страхует от нулевого
        прямоугольника, если модель окажется на границе.
        """
        axins = self.insets.get(oid)
        o = self.model.objects.get(oid)
        if axins is None or o is None:
            return
        try:
            parent = axins._pycasso_parent
            inv = parent.transAxes.inverted()
            x0, y0 = inv.transform((o['x'], o['y']))
            x1, y1 = inv.transform((o['x'] + o['w'], o['y'] + o['h']))
            fx0, fx1 = sorted((float(x0), float(x1)))
            fy0, fy1 = sorted((float(y0), float(y1)))
            _apply_inset_bounds(
                axins,
                (fx0, fy0,
                 max(fx1 - fx0, _INSET_MIN_SIZE),
                 max(fy1 - fy0, _INSET_MIN_SIZE)))
        except Exception as exc:
            # motion приходит на каждый пиксель — предупреждаем один раз.
            if not getattr(self, '_inset_resize_warned', False):
                self._inset_resize_warned = True
                print(f"[pycasso] Не удалось изменить размер врезки: {exc}")

    # ------ рамки выделения (временные artists) ------

    def _frames_visible(self):
        return bool(self.model.selection)

    def _refresh_frames(self, sync_from_artists=False):
        if sync_from_artists:
            self._sync_all()
        visible = self._frames_visible()
        for oid in list(self.frames):
            fr = self.frames[oid]
            on = visible and oid in self.model.selection
            fr['rect'].set_visible(on)
            for hp in fr['handles'].values():
                hp.set_visible(on)
        if not visible:
            return
        try:
            renderer = self.fig.canvas.get_renderer()
        except Exception:
            return
        for oid in self.model.selection:
            try:
                bb = self._bbox_px(oid, renderer)
            except Exception:
                continue
            if bb is None:
                continue
            fr = self.frames.get(oid)
            if fr is None:
                # Маркеры есть у всех объектов, включая врезки: ресайз
                # врезки углами — тикет inset-axes 03.
                fr = self._make_frames()
                self.frames[oid] = fr
            x, y, w, h = bb
            fr['rect'].set_bounds(x - _SEL_PAD, y - _SEL_PAD,
                                  w + 2 * _SEL_PAD,
                                  h + 2 * _SEL_PAD)
            corners = {'nw': (x - _SEL_PAD, y - _SEL_PAD),
                       'ne': (x + w + _SEL_PAD, y - _SEL_PAD),
                       'sw': (x - _SEL_PAD, y + h + _SEL_PAD),
                       'se': (x + w + _SEL_PAD, y + h + _SEL_PAD)}
            for name, (cx, cy) in corners.items():
                fr['handles'][name].set_bounds(
                    cx - _SEL_HANDLE_SIZE / 2, cy - _SEL_HANDLE_SIZE / 2,
                    _SEL_HANDLE_SIZE, _SEL_HANDLE_SIZE)

    def _make_frames(self):
        tr = self._mtrans.IdentityTransform()
        rect = self._Rect((0, 0), 1, 1, fill=False,
                          edgecolor=_SEL_COLOR, linewidth=1,
                          linestyle=(0, (4, 3)), transform=tr,
                          clip_on=False, zorder=1e6, visible=False)
        rect._pycasso_frame = True
        self.fig.add_artist(rect)
        handles = {}
        for name in ('nw', 'ne', 'sw', 'se'):
            hp = self._Rect((0, 0), 1, 1, facecolor='white',
                            edgecolor=_SEL_COLOR, linewidth=1.5,
                            transform=tr, clip_on=False, zorder=1e6 + 1,
                            visible=False)
            hp._pycasso_frame = True
            self.fig.add_artist(hp)
            handles[name] = hp
        return {'rect': rect, 'handles': handles}

    def disconnect(self):
        for c, cid in self.cids:
            try:
                c.mpl_disconnect(cid)
            except Exception:
                pass
        for fr in self.frames.values():
            for p in (fr['rect'], *fr['handles'].values()):
                try:
                    self.fig.artists.remove(p)
                except Exception:
                    pass
        self.frames = {}
        self.model.selection = []
        self._hist_before = None
        _selection_suppress[0] = False


# ---------- Публичный API ----------

def init(name):
    """Инициализация сессии. Загружает plotX.json, если он есть.

    Файл формата 2 читается по секциям: ``texts`` — подписи (как раньше),
    ``insets`` — прямоугольники врезок. Файл без маркера формата читается
    как старый плоский словарь подписей; врезок в нём нет.
    """
    _state['name'] = name
    _state['json_path'] = f"{name}.json"
    _state['annotations'] = []
    _state['insets'] = []
    _state['saved'] = {}
    _state['saved_insets'] = {}
    _state['counter'] = {}

    if os.path.exists(_state['json_path']):
        _state['saved'], _state['saved_insets'] = _read_session_file(
            _state['json_path'])
        print(f"[pycasso] Загружено {len(_state['saved'])} позиций и "
              f"{len(_state['saved_insets'])} врезок из {_state['json_path']}")
    else:
        print(f"[pycasso] Новая сессия '{name}'")

    if _INTERACTIVE_MODE and _is_static_backend():
        print(
            "[pycasso] ВНИМАНИЕ: в subprocess-редакторе backend остался статичным "
            f"({matplotlib.get_backend()}). Убедитесь, что 'import pycasso' стоит "
            "ДО 'import matplotlib.pyplot' и не вызывайте matplotlib.use('Agg')."
        )


def figure(*args, **kwargs):
    """Как plt.figure, но num (первый аргумент) инициализирует сессию pycasso.

    pycasso.figure('plotname', dpi=500) — то же, что
        pycasso.init('plotname') + plt.figure('plotname', dpi=500):
    позиции подписей будут сохраняться в plotname.json.

    num можно передать и по ключу (pycasso.figure(num='plotname')); если num
    не задан, сессия не меняется и вызов полностью эквивалентен plt.figure
    (остальные аргументы — как у plt.figure). Повторный вызов pycasso.figure
    начинает новую сессию (как повторный pycasso.init): список правимых
    подписей сбрасывается.
    """
    if args:
        if args[0] is not None:
            init(args[0])
    elif kwargs.get('num') is not None:
        init(kwargs['num'])
    return plt.figure(*args, **kwargs)


def inset_axes(bounds, ax=None, *, name, **kwargs):
    """Создаёт врезку (inset axes) с обязательным именем.

    bounds = [x0, y0, w, h] — прямоугольник в долях родительских осей
    (как у Axes.inset_axes при transform по умолчанию): x0/y0 — левый
    нижний угол, w/h — ширина и высота. Проверяется до создания осей:
    нужно 4 числа, w > 0, h > 0.

    name — keyword-only, обязательное имя врезки: ключ в json сессии.
    Непустая строка, уникальная в пределах сессии (все фигуры): json один
    на сессию. Отсутствие name — TypeError, не строка — TypeError,
    пустая строка — ValueError, повторное имя — ValueError. Запись с тем
    же именем, прочитанная из json, дубликатом не считается — это
    восстановление.

    ax — родительские оси (по умолчанию текущие). Остальные kwargs
    (transform, zorder, ...) передаются в Axes.inset_axes.

    Если в json есть запись этого имени, к прямоугольнику из вызова
    применяются сохранённые ``offset`` (смещение x0/y0) и ``size_scale``
    (множитель w/h); итоговые w/h ограничиваются снизу 0.05 — тем же
    минимумом, что при интерактивном ресайзе. Прямоугольник, заданный в
    коде без сохранённой записи, не ограничивается.

    Возвращает настоящий matplotlib.axes.Axes (без обёрток). На осях
    выставляются атрибуты, которыми пользуются редактор и сохранение:

        _pycasso_inset = True
        _pycasso_name — имя (ключ json);
        _pycasso_parent — родительские оси;
        _pycasso_base_bounds — прямоугольник из вызова;
        _pycasso_bounds — текущий прямоугольник в долях родительских осей;
        _pycasso_editable — False, если задан явный transform, отличный от
            parent.transAxes: прямоугольник такой врезки задан в чужих
            координатах, смещения в них не определены, поэтому она не
            попадает в редактор и в json.

    Врезки регистрируются в ``_state['insets']`` отдельно от подписей:
    порядок и идентификаторы подписей в контроллере не меняются.
    """
    if not isinstance(name, str):
        raise TypeError(f"[pycasso] name врезки должен быть строкой, "
                        f"получено {type(name).__name__}")
    if name == '':
        raise ValueError("[pycasso] name врезки не может быть пустой строкой")

    if isinstance(bounds, (str, bytes)):
        raise ValueError("[pycasso] bounds врезки должен быть "
                         "последовательностью из 4 чисел [x0, y0, w, h]")
    try:
        if len(bounds) != 4:
            raise ValueError
        raw = tuple(bounds)
    except (TypeError, ValueError):
        raise ValueError("[pycasso] bounds врезки должен быть "
                         "последовательностью из 4 чисел [x0, y0, w, h]") from None
    if not all(isinstance(v, numbers.Real) for v in raw):
        # Числовые строки ('0.1') не принимаем: это не числа, и молчаливое
        # приведение скрывает ошибку в вызове.
        raise ValueError("[pycasso] bounds врезки должен быть "
                         "последовательностью из 4 чисел [x0, y0, w, h]")
    base = tuple(float(v) for v in raw)
    if not (base[2] > 0 and base[3] > 0):
        raise ValueError(f"[pycasso] bounds врезки: w и h должны быть > 0, "
                         f"получено w={base[2]}, h={base[3]}")

    for other in _state['insets']:
        if getattr(other, '_pycasso_name', None) == name:
            raise ValueError(f"[pycasso] врезка с именем '{name}' уже "
                             "создана в этой сессии")

    parent = plt.gca() if ax is None else ax
    transform = kwargs.get('transform')
    editable = transform is None or transform is parent.transAxes

    applied = base
    saved = _state['saved_insets'].get(name) if editable else None
    if isinstance(saved, dict):
        try:
            applied = _restored_inset_bounds(base, saved)
        except (TypeError, ValueError) as e:
            print(f"[pycasso] Запись врезки '{name}' в json повреждена "
                  f"({type(e).__name__}: {e}) — беру прямоугольник из кода.")
            applied = base

    axins = parent.inset_axes(list(applied), **kwargs)
    axins._pycasso_inset = True
    axins._pycasso_name = name
    axins._pycasso_parent = parent
    axins._pycasso_base_bounds = base
    axins._pycasso_bounds = tuple(float(v) for v in applied)
    axins._pycasso_editable = editable
    _state['insets'].append(axins)
    return axins


def _make_key(text):
    n = _state['counter'].get(text, 0)
    _state['counter'][text] = n + 1
    return text if n == 0 else f"{text}#{n}"


def annotate(text, xy, xytext=None, ax=None, **kwargs):
    """Аналог plt.annotate. Использует сохранённые позиции, если они есть.

    ax — необязательные оси, на которых нарисовать аннотацию (по умолчанию,
    как у plt.annotate, — текущие оси). Это позволяет подписывать графики
    на конкретных осях: pycasso.annotate(s, xy, ax=ax3), в том числе на осях
    twinx/twiny и на нескольких панелях одной фигуры.

    Стрелка (arrowprops): в редакторе можно перетаскивать не только текст,
    но и кончик стрелки — хвататься курсором рядом с остриём (~12 px).
    В json хранится НЕ абсолютная позиция, а СМЕЩЕНИЕ относительно
    координат, переданных в этот вызов: {"offset": [dx, dy]} для текста
    и {"offset": [dx, dy], "tip_offset": [dx, dy]} для перетащенного
    кончика (смещение в системах textcoords и xycoords соответственно).
    Благодаря этому при изменении масштаба данных (xlim/ylim, самих
    данных) достаточно поправить координаты в вызове — сохранённые
    смещения остаются осмысленными, и подпись «едет» вместе с базовой
    точкой. Старые форматы json (абсолютные [x, y] и
    {"text": [...], "tip": [...]}) по-прежнему читаются.

    Изменённый в редакторе размер (рамка с угловыми маркерами, тикет 02)
    сохраняется как {"scale": k} — коэффициент относительно fontsize
    этого вызова; отсутствие поля означает масштаб 1.0.

    Закреплённый кончик рисуется всегда, даже если вышел за пределы осей
    (annotation_clip=False, если он не задан явно): иначе аннотация молча
    исчезла бы при повторном запуске с сохранённой точкой за осями.
    """
    if ax is None:
        ax = plt.gca()
    key = _make_key(text)

    pin_tip = False
    if xytext is None:
        xlim, ylim = ax.get_xlim(), ax.get_ylim()
        dx = 0.05 * (xlim[1] - xlim[0])
        dy = 0.05 * (ylim[1] - ylim[0])
        xytext = (xy[0] + dx, xy[1] + dy)

    # База — координаты этого вызова (для xytext без аргумента — вычисленный
    # дефолт). В json хранится смещение относительно базы, поэтому при
    # изменении масштаба данных смещение остаётся осмысленным.
    base_text = (float(xytext[0]), float(xytext[1]))
    base_tip = (float(xy[0]), float(xy[1]))

    text_offset = None
    tip_offset = None
    scale = None
    saved = _state['saved'].get(key)
    if saved is not None:
        if isinstance(saved, dict) and ('offset' in saved or 'tip_offset' in saved):
            # Новый формат — смещения.
            if saved.get('offset') is not None:
                text_offset = tuple(saved['offset'])
            if saved.get('tip_offset') is not None:
                tip_offset = tuple(saved['tip_offset'])
            if saved.get('scale') is not None:
                scale = float(saved['scale'])
        elif isinstance(saved, dict):
            # Старый формат — абсолютные позиции: переводим в смещение.
            if 'text' in saved:
                t = saved['text']
                text_offset = (t[0] - base_text[0], t[1] - base_text[1])
            if 'tip' in saved:
                p = saved['tip']
                tip_offset = (p[0] - base_tip[0], p[1] - base_tip[1])
        else:
            text_offset = (saved[0] - base_text[0], saved[1] - base_text[1])

    if text_offset is not None:
        xytext = (base_text[0] + text_offset[0], base_text[1] + text_offset[1])
    if tip_offset is not None:
        xy = (base_tip[0] + tip_offset[0], base_tip[1] + tip_offset[1])
        pin_tip = True

    # База размера: fontsize из вызова (или rcParams). Коэффициент
    # масштаба из json применяется К БАЗЕ (а не накопленно), как
    # смещения — к координатам вызова. Восстановленный коэффициент
    # запоминается на артисте (_pycasso_scale): повторное редактирование
    # в новой сессии накапливает масштаб относительно него.
    try:
        base_fs = float(kwargs.get('fontsize') or matplotlib.rcParams['font.size'])
    except (TypeError, ValueError):  # fontsize='large' и т.п.
        base_fs = float(matplotlib.rcParams['font.size'])

    ann = InteractiveAnnotation(text, xy, xytext=xytext, **kwargs)
    ann._pycasso_base_text = base_text
    ann._pycasso_base_tip = base_tip
    ann._pycasso_base_fontsize = base_fs
    if scale is not None:
        ann._pycasso_scale = scale
        ann.set_fontsize(base_fs * scale)
    if pin_tip:
        ann._pycasso_tip_pinned = True
        if kwargs.get('annotation_clip') is None:
            ann.set_annotation_clip(False)
    ax.add_artist(ann)
    _state['annotations'].append((ann, key))
    return ann


def text(x, y, s, fontdict=None, ax=None, **kwargs):
    """Аналог plt.text. Использует сохранённую позицию, если она есть.

    ax — необязательные оси, на которых нарисовать текст (по умолчанию,
    как у plt.text, — текущие оси).

    Ключ в json — сам текст s (как у annotate); при дублях добавляется
    суффикс '#N'. В json хранится СМЕЩЕНИЕ относительно координат (x, y)
    этого вызова: {"offset": [dx, dy]} в тех координатах, что заданы при
    вызове (по умолчанию — данные, можно передать и transform, например
    ax.transAxes). При изменении масштаба данных достаточно поправить
    (x, y) в вызове — подпись останется на сохранённом смещении от неё.
    Старый формат (абсолютные [x, y]) по-прежнему читается.

    Изменённый в редакторе размер сохраняется в той же записи как
    {"scale": k} — коэффициент относительно fontsize этого вызова
    (fontdict учитывается); отсутствие поля означает масштаб 1.0.
    """
    if ax is None:
        ax = plt.gca()
    s = '' if s is None else str(s)
    key = _make_key(s)

    base = (float(x), float(y))
    scale = None
    saved = _state['saved'].get(key)
    if saved is not None:
        if isinstance(saved, dict) and saved.get('offset') is not None:
            off = saved['offset']
            x, y = base[0] + off[0], base[1] + off[1]
        elif isinstance(saved, dict) and 'text' in saved:
            x, y = tuple(saved['text'])
        elif not isinstance(saved, dict):
            x, y = saved
        if isinstance(saved, dict) and saved.get('scale') is not None:
            scale = float(saved['scale'])

    if fontdict:
        kwargs = {**fontdict, **kwargs}

    # База размера — fontsize этого вызова (или rcParams); коэффициент
    # из json применяется к базе (аналог смещений позиций). Восстановленный
    # коэффициент запоминается на артисте (_pycasso_scale): повторное
    # редактирование в новой сессии накапливает масштаб относительно него.
    try:
        base_fs = float(kwargs.get('fontsize') or matplotlib.rcParams['font.size'])
    except (TypeError, ValueError):  # fontsize='large' и т.п.
        base_fs = float(matplotlib.rcParams['font.size'])

    t = InteractiveText(x, y, s, **kwargs)
    t._pycasso_base_text = base
    t._pycasso_base_fontsize = base_fs
    if scale is not None:
        t._pycasso_scale = scale
        t.set_fontsize(base_fs * scale)
    ax.add_artist(t)
    _state['annotations'].append((t, key))
    return t


def _save_positions():
    """Сохраняет позиции как СМЕЩЕНИЯ от координат вызова конструктора.

    База (координаты из text()/annotate()) запоминается на артисте при
    создании (_pycasso_base_text / _pycasso_base_tip), поэтому в json
    попадает разность «выбранное в редакторе − заданное в коде». Такой
    json переживает изменение масштаба данных: достаточно поправить
    координаты в коде, смещения останутся корректными.

    Файл пишется в формате 2 (§4): маркер ``_pycasso_format`` и секции
    ``texts`` (подписи, прежний вид) и ``insets`` (живые редактируемые
    врезки сессии, включая нетронутые). Перезапись цельная: в файле
    остаются только текущие подписи и врезки.
    """
    texts = {}
    for ann, key in _state['annotations']:
        pos = ann.get_position()
        base = getattr(ann, '_pycasso_base_text', None)
        if base is not None:
            entry = {'offset': [float(pos[0] - base[0]),
                                float(pos[1] - base[1])]}
        else:
            # Артист создан без базы (напрямую добавлен в список) —
            # смещение нулевое, позиция берётся из кода.
            entry = {'offset': [0.0, 0.0]}
        if (getattr(ann, 'arrow_patch', None) is not None
                and getattr(ann, '_pycasso_tip_pinned', False)):
            # У стрелки закреплён кончик — сохраняем и его смещение.
            try:
                base_tip = getattr(ann, '_pycasso_base_tip', None)
                if base_tip is not None:
                    entry['tip_offset'] = [float(ann.xy[0] - base_tip[0]),
                                           float(ann.xy[1] - base_tip[1])]
                else:
                    entry['tip_offset'] = [0.0, 0.0]
            except Exception:
                pass  # экзотические единицы — кончик не сохраняем
        # Изменённый размер — только у объектов, которые тянули за угол
        # (тикет 02): коэффициент относительно fontsize вызова. Не менявшие
        # размер объекты поля 'scale' не получают (порог — от численного
        # шума накопления).
        sc = getattr(ann, '_pycasso_scale', 1.0)
        if abs(sc - 1.0) > 1e-9:
            entry['scale'] = float(sc)
        texts[key] = entry

    insets = {}
    for axins in _state['insets']:
        # Врезки с чужим transform (неизменяемые) в файл не идут. Реестр
        # сессии, как и для подписей, не чистится при закрытии фигуры.
        if not getattr(axins, '_pycasso_editable', False):
            continue
        name = getattr(axins, '_pycasso_name', None)
        base = getattr(axins, '_pycasso_base_bounds', None)
        cur = getattr(axins, '_pycasso_bounds', None)
        if name is None or base is None or cur is None:
            continue
        entry = {'offset': [float(cur[0] - base[0]),
                            float(cur[1] - base[1])]}
        sw = float(cur[2]) / float(base[2]) if base[2] else 1.0
        sh = float(cur[3]) / float(base[3]) if base[3] else 1.0
        # Нетронутый размер поле не засоряет: отсутствие = [1, 1].
        if abs(sw - 1.0) > 1e-9 or abs(sh - 1.0) > 1e-9:
            entry['size_scale'] = [sw, sh]
        insets[name] = entry

    data = {
        '_pycasso_format': _SESSION_FORMAT_VERSION,
        'texts': texts,
        'insets': insets,
    }
    with open(_state['json_path'], 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    _state['saved'] = texts
    _state['saved_insets'] = insets
    print(f"[pycasso] Сохранено {len(texts)} позиций и {len(insets)} врезок "
          f"в {_state['json_path']}")


def _selection_controllers(figs):
    """Создаёт контроллеры выделения для фигур (до enable_dragging —
    их обработчики нажатия должны срабатывать раньше _Draggable)."""
    controllers = []
    for f in figs:
        try:
            controllers.append(_SelectionController(f))
        except Exception as e:
            print(f"[pycasso] Рамки выделения недоступны "
                  f"({type(e).__name__}: {e}) — работает обычный drag.")
    return controllers


def _snapshot_annotation_state():
    """
    Снимок состояния всех наших артистов и врезок (тикет 02
    keyboard-history). Общий компонент bare-редактора и pyplot-ветки
    (тикет 04): вызывается ДО включения drag — выход по Esc/крестику
    возвращает объекты ровно к этому состоянию (ни одна правка сессии не
    «протекает» в последующий savefig() того же процесса).

    Для врезок снимок — прямоугольник в долях родительских осей
    (_pycasso_bounds): позиция в координатах вызова, без пикселей.
    """
    snaps = []
    for ann, _k in _state['annotations']:
        s = {'position': tuple(ann.get_position())}
        if getattr(ann, 'arrow_patch', None) is not None:
            try:
                s['xy'] = (float(ann.xy[0]), float(ann.xy[1]))
            except Exception:
                pass  # экзотические xycoords — не восстанавливаем кончик
        s['fontsize'] = float(ann.get_fontsize())
        s['scale'] = getattr(ann, '_pycasso_scale', None)
        s['tip_pinned'] = getattr(ann, '_pycasso_tip_pinned', False)
        if hasattr(ann, 'get_annotation_clip'):
            # только у Annotation (при drag'е кончика включается
            # annotation_clip=False — при отмене возвращаем как было)
            s['annotation_clip'] = ann.get_annotation_clip()
        snaps.append((ann, s))
    for axins in _state['insets']:
        if not getattr(axins, '_pycasso_editable', False):
            continue
        b = getattr(axins, '_pycasso_bounds', None)
        if b is None:
            continue
        snaps.append((axins, {'inset_bounds': tuple(float(v) for v in b)}))
    return snaps


def _restore_annotation_state(snaps):
    """Откат артистов и врезок к снимку _snapshot_annotation_state()."""
    for ann, s in snaps:
        if 'inset_bounds' in s:
            try:
                _apply_inset_bounds(ann, s['inset_bounds'])
            except Exception as e:
                print(f"[pycasso] Не удалось вернуть прямоугольник врезки "
                      f"({type(e).__name__}: {e}).")
            continue
        try:
            ann.set_position(s['position'])
            if 'xy' in s:
                ann.xy = s['xy']
            ann.set_fontsize(s['fontsize'])
            if s['scale'] is None:
                if hasattr(ann, '_pycasso_scale'):
                    del ann._pycasso_scale
            else:
                ann._pycasso_scale = s['scale']
            ann._pycasso_tip_pinned = s['tip_pinned']
            if 'annotation_clip' in s:
                ann.set_annotation_clip(s['annotation_clip'])
        except Exception as e:
            print(f"[pycasso] Не удалось вернуть исходное состояние "
                  f"объекта ({type(e).__name__}: {e}).")


def _enable_drag_and_save():
    """
    Включает drag и обработку закрытия окна редактора в pyplot-ветке
    (backend уже интерактивный: обычный терминал, subprocess-редактор
    или запасной путь с переключением backend'а).

    Семантика закрытия (тикет 04 keyboard-history, согласована с
    bare-редактором тикета 02): **Enter — сохранить** (json пишется,
    как при закрытии раньше); **Esc или крестик окна — отмена**: json
    не пишется, а все артисты возвращаются к состоянию на входе в
    редактор (снимок выше). Крестик и plt.close(f) приходят как обычный
    close_event БЕЗ метки — это и есть отмена; Esc/Enter выставляют
    метку `fig._pycasso_close_save` (False/True) в своих обработчиках
    (_bind_escape_to_windows) до закрытия окна.
    """
    figs = _editable_figs()
    if not figs:
        print("[pycasso] Нет аннотаций/текста и врезок для редактирования")
        return
    controllers = _selection_controllers(figs)

    # Снимок артистов ДО включения drag: точка отката Esc/крестика.
    artist_snapshot = _snapshot_annotation_state()

    for ann, _ in _state['annotations']:
        ann.enable_dragging()

    # Новая сессия редактора: история undo/redo не переживает окно.
    _editor_history.reset()
    # Ctrl+Z/Ctrl+Y в pyplot-ветке (тикет 03 keyboard-history) —
    # два механизма, как у Esc; переиспользуется история тикета 01.
    _bind_history_keys_to_windows()

    fig = plt.gcf()
    # Сбрасываем устаревший флаг прошлой сессии на этой фигуре (ревью
    # тикета 04): иначе Enter прошлой сессии заставил бы крестик текущей
    # сохранить вместо отмены.
    if hasattr(fig, '_pycasso_close_save'):
        del fig._pycasso_close_save
    handled = [False]

    def on_close(event):
        if handled[0]:
            return
        handled[0] = True
        # Метку ставят только Esc (False) и Enter (True); крестик/plt.close
        # без метки = отмена, как Esc (тикет 04).
        save = getattr(fig, '_pycasso_close_save', False)
        if hasattr(fig, '_pycasso_close_save'):
            del fig._pycasso_close_save  # не переживает сессию редактора
        if save:
            _save_positions()
        else:
            _restore_annotation_state(artist_snapshot)
        for ann, _ in _state['annotations']:
            ann.disable_dragging()
        # рамки выделения — временные artists: снимаем их, чтобы не
        # остались в фигуре и не попали в последующий savefig
        for c in controllers:
            c.disconnect()
        # История undo/redo не переживает закрытие окна редактора:
        # после close Ctrl+Z/Ctrl+Y больше ничего не делают.
        _editor_history.reset()

    fig.canvas.mpl_connect('close_event', on_close)

    if _AUTOCLOSE_MS > 0:
        # Автозакрытие эквивалентно Enter (сохранение), как в bare-редакторе:
        # автотесты без человека закрывают pyplot-ветку записью json.
        # Таймер matplotlib живёт в цикле событий GUI-backend'а — отдельные
        # потоки и Tk-корень для этого не нужны.
        def _autoclose():
            try:
                fig._pycasso_close_save = True
                plt.close(fig)
            except Exception:
                pass

        try:
            t = fig.canvas.new_timer(interval=int(_AUTOCLOSE_MS))
            t.single_shot = True
            t.add_callback(_autoclose)
            t.start()
        except Exception as e:
            print(f"[pycasso] Автозакрытие недоступно "
                  f"({type(e).__name__}: {e}).")

    print("[pycasso] Редактор: перетащите аннотации/текст (и кончики "
          "стрелок — рядом с остриём) или врезку — за её тело. Enter — "
          "сохранить и выйти, "
          "Esc/крестик — отмена без сохранения. Клик выделяет объект "
          "рамкой; угловые квадраты — размер (у подписи — "
          "пропорционально, у врезки — свободно, Shift — "
          "пропорционально; минимум 5% осей); Ctrl+клик — "
          "мультивыделение. "
          "Ctrl+Z/Ctrl+Y — отмена/повтор последнего действия.")


def _reload_and_apply_positions():
    if not os.path.exists(_state['json_path']):
        return
    _state['saved'], _state['saved_insets'] = _read_session_file(
        _state['json_path'])
    for ann, key in _state['annotations']:
        entry = _state['saved'].get(key)
        if entry is None:
            continue
        if isinstance(entry, dict) and ('offset' in entry or 'tip_offset' in entry):
            # Новый формат — смещения от координат вызова.
            base_text = getattr(ann, '_pycasso_base_text', None)
            if entry.get('offset') is not None and base_text is not None:
                ann.set_position((base_text[0] + entry['offset'][0],
                                  base_text[1] + entry['offset'][1]))
            tip_off = entry.get('tip_offset')
            if (tip_off is not None
                    and getattr(ann, 'arrow_patch', None) is not None):
                try:
                    base_tip = getattr(ann, '_pycasso_base_tip', None)
                    if base_tip is not None:
                        ann.xy = (base_tip[0] + tip_off[0],
                                  base_tip[1] + tip_off[1])
                        ann._pycasso_tip_pinned = True
                except Exception:
                    pass
        elif isinstance(entry, dict):
            # Старый формат — абсолютные позиции.
            if 'text' in entry:
                ann.set_position(tuple(entry['text']))
            if ('tip' in entry
                    and getattr(ann, 'arrow_patch', None) is not None):
                try:
                    ann.xy = tuple(entry['tip'])
                    ann._pycasso_tip_pinned = True
                except Exception:
                    pass
        else:
            ann.set_position(tuple(entry))
        # Изменённый размер (тикет 02): коэффициент относительно базы,
        # запомненной при создании (_pycasso_base_fontsize). Старые
        # форматы поля 'scale' не имеют — масштаб остаётся 1.0.
        # Коэффициент запоминается на артисте (_pycasso_scale), чтобы
        # повторное редактирование накапливало масштаб от него.
        if isinstance(entry, dict) and entry.get('scale') is not None:
            ann._pycasso_scale = float(entry['scale'])
            base_fs = getattr(ann, '_pycasso_base_fontsize', None)
            if base_fs is not None:
                try:
                    ann.set_fontsize(base_fs * float(entry['scale']))
                except Exception:
                    pass
    # Прямоугольники врезок: после subprocess-редактора (Enter) родитель
    # применяет сохранённые offset/size_scale к уже созданным осям.
    for axins in _state['insets']:
        if not getattr(axins, '_pycasso_editable', False):
            continue
        name = getattr(axins, '_pycasso_name', None)
        base = getattr(axins, '_pycasso_base_bounds', None)
        entry = _state['saved_insets'].get(name)
        if entry is None or base is None or not isinstance(entry, dict):
            continue
        try:
            _apply_inset_bounds(axins, _restored_inset_bounds(base, entry))
        except Exception as e:
            print(f"[pycasso] Не удалось применить прямоугольник врезки "
                  f"'{name}' ({type(e).__name__}: {e}).")
    try:
        plt.gcf().canvas.draw_idle()
    except Exception:
        pass


def _is_static_backend():
    """
    True, если текущий backend НЕ умеет открывать интерактивные окна.

    Важно: любой backend вида 'module://...' (inline в Spyder/Jupyter,
    ipympl и т.п.) считаем статичным — настоящий drag-редактор с окном
    на нём не работает.
    """
    name = matplotlib.get_backend().lower()
    if name.startswith('module://'):
        short = name[len('module://'):].rsplit('.', 1)[-1]
        return short not in _GUI_BACKENDS
    return name not in _GUI_BACKENDS


def _pick_interactive_backend():
    #for name in ('TkAgg', 'QtAgg', 'Qt5Agg', 'WXAgg', 'MacOSX'):
    for name in ('QtAgg', 'Qt5Agg', 'TkAgg', 'WXAgg', 'MacOSX'):
        try:
            if name == 'TkAgg':
                import tkinter  # noqa: F401
            elif name.startswith('Qt'):
                ok = False
                for mod in ('PyQt6', 'PyQt5', 'PySide6', 'PySide2'):
                    try:
                        __import__(mod)
                        ok = True
                        break
                    except ImportError:
                        continue
                if not ok:
                    continue
            elif name == 'WXAgg':
                import wx  # noqa: F401
            elif name == 'MacOSX' and sys.platform != 'darwin':
                continue
            return name
        except ImportError:
            continue
    return None


def _find_script():
    """
    Путь к запущенному .py-файлу. В Spyder sys.argv[0] обычно корректен,
    но надёжнее взять __file__ из глобсов модуля, вызвавшего interactive().
    Идём по стеку вверх и пропускаем собственные модули библиотеки
    (глубина вызова может быть interactive -> _run_editor_subprocess -> сюда).
    """
    own = os.path.abspath(__file__)
    path = None
    try:
        frame = sys._getframe(1)
        while frame is not None:
            candidate = frame.f_globals.get('__file__')
            if candidate and os.path.abspath(candidate) != own:
                path = candidate
                break
            frame = frame.f_back
    except Exception:
        pass
    if not path:
        path = sys.argv[0] if sys.argv else None
    return os.path.abspath(path) if path else None


def _read_json_bytes(path):
    """Байты файла или None (нет файла/ошибка чтения) — для сравнения до/после."""
    try:
        if os.path.exists(path):
            with open(path, 'rb') as f:
                return f.read()
    except Exception:
        pass
    return None


def _run_editor_subprocess(backend):
    """Запасной путь: перезапуск скрипта в отдельном процессе."""
    script = _find_script()
    if not script or not script.endswith('.py') or not os.path.exists(script):
        print(f"[pycasso] subprocess-режим работает только из .py-файла "
              f"(сейчас: {script!r}).")
        return

    PopenClass = _get_unhooked_popen()

    env = os.environ.copy()
    env['_PYCASSO_INTERACTIVE'] = '1'
    env['_PLTA_INTERACTIVE'] = '1'  # совместимость со старыми копиями
    env['_PYCASSO_BACKEND'] = backend
    env['MPLBACKEND'] = backend

    print(f"[pycasso] Открываю интерактивный редактор в отдельном процессе ({backend})…")
    # Никаких CREATE_NEW_CONSOLE / startupinfo не требуется: GUI-окно создаёт
    # сам matplotlib в дочернем процессе, и видимость родительской консоли на
    # него не влияет. Диагностику даёт код возврата ниже.

    # Запоминаем json ДО редактора: если ребёнок вышел отменой (Esc/крестик,
    # тикет 04), файл не изменился — родитель не применяет никаких новых
    # позиций (откат произошёл в самом ребёнке).
    before = _read_json_bytes(_state['json_path'])

    proc = PopenClass([sys.executable, script] + sys.argv[1:], env=env)
    proc.wait()

    if proc.returncode != 0:
        print(f"[pycasso] Редактор завершился с ошибкой (код {proc.returncode}). "
              f"Запустите скрипт в обычном терминале, чтобы увидеть текст ошибки.")

    after = _read_json_bytes(_state['json_path'])

    if after != before:
        _reload_and_apply_positions()
        print(f"[pycasso] Готово. Позиции сохранены в {_state['json_path']}")
    else:
        # Esc/крестик в редакторе: json не менялся — состояние родителя
        # остаётся ровно тем, что было на входе в interactive().
        print("[pycasso] Редактор закрыт без сохранения (отмена) — "
              "позиции не менялись.")


# ---------- Перенос фигур между backend'ами ----------

# Начиная с matplotlib 3.9 plt.switch_backend() больше не переносит уже
# открытые фигуры на новый backend, а с 3.10 — просто оставляет их на
# старом (например Agg) canvas: plt.show() тогда лишь предупреждает
# "FigureCanvasAgg is non-interactive, and thus cannot be shown" и окна
# не открывает (в matplotlib <= 3.8 switch_backend переносил фигуры сам).
# Поэтому переносим фигуры сами — и перед переключением (чтобы matplotlib
# не закрыл их за нашей спиной), и после него.

def _detach_all_figs():
    """
    Снимает все менеджеры фигур с pyplot (Gcf) и возвращает список фигур.
    У статичных менеджеров destroy() не порождает close_event, так что это
    безопасно; главное — Gcf пустеет, и switch_backend не закроет фигуры
    (matplotlib 3.9) и не бросит их на старом canvas (matplotlib 3.10).
    """
    from matplotlib import _pylab_helpers
    figs = []
    for mng in list(_pylab_helpers.Gcf.get_all_fig_managers()):
        fig = mng.canvas.figure
        if all(fig is not f for f in figs):
            figs.append(fig)
        try:
            fig.canvas.manager = None  # как в старом switch_backend
            _pylab_helpers.Gcf.destroy(mng)
        except Exception:
            pass
    # фигуры без менеджера (например, окно редактора уже закрыли),
    # на которых остались наши подписи/врезки, тоже нужно вернуть:
    for fig in _editable_figs():
        if all(fig is not f for f in figs):
            figs.append(fig)
    return figs


def _reattach_figs(figs):
    """Регистрирует фигуры под ТЕКУЩИЙ backend (новые canvas и менеджеры)."""
    from matplotlib import _pylab_helpers
    try:
        backend_mod = plt._get_backend_mod()
    except Exception as e:
        print(f"[pycasso] Не удалось получить текущий backend: {e}")
        return
    done = []
    for fig in figs:
        if any(fig is f for f in done):
            continue
        done.append(fig)
        try:
            fig.canvas.manager = None
            _pylab_helpers.Gcf.destroy(fig.number)
        except Exception:
            pass
        try:
            manager = backend_mod.new_figure_manager_given_figure(fig.number, fig)
            # _set_new_active_manager — то, чем pyplot "усыновляет" менеджер:
            # регистрирует в Gcf, ставит _cidgcf, синхронизирует номер и заголовок
            adopt = getattr(_pylab_helpers.Gcf, "_set_new_active_manager", None)
            if adopt is not None:
                adopt(manager)
            else:
                _pylab_helpers.Gcf.set_active(manager)
        except Exception as e:
            print(f"[pycasso] Не удалось открыть фигуру №{fig.number} "
                  f"на backend {matplotlib.get_backend()}: {e}")


def _annotations_figs_registered():
    """True, если фигуры с нашими подписями/врезками зарегистрированы в pyplot."""
    from matplotlib import _pylab_helpers
    managers = _pylab_helpers.Gcf.get_all_fig_managers()
    our_figs = _editable_figs()
    return any(mng.canvas.figure is f for mng in managers for f in our_figs)


def _snapshot_figs(figs):
    """
    Точный снимок размеров и dpi фигур.

    Реальные GUI-backend'ы при показе окна САМИ меняют фигуру:
    - на HiDPI-экране figure.dpi умножается на device pixel ratio
      (backend_bases._set_device_pixel_ratio: fig._set_dpi(ratio * fig._original_dpi));
    - resizeEvent перезаписывает размер фигуры по фактическому размеру
      виджета после раскладки окна (backend_qt.resizeEvent:
      fig.set_size_inches(winch, hinch, forward=False)).

    Поэтому снимок делается ДО переключения backend, а возвращается
    ПОСЛЕ возврата на исходный backend — тогда фигура отрисовывается
    (в Plots-панели Spyder / в inline-выводе) ровно в исходных
    размере и dpi.
    """
    snap = []
    for fig in figs:
        try:
            snap.append((fig,
                         tuple(float(v) for v in fig.get_size_inches()),
                         float(fig.get_dpi())))
        except Exception:
            pass
    return snap


def _restore_fig_geometry(snap):
    """Возвращает фигурам точные размер и dpi из снимка."""
    for fig, size, dpi in snap:
        try:
            fig.set_size_inches(size[0], size[1], forward=False)
            fig.set_dpi(dpi)
        except Exception as e:
            print(f"[pycasso] Не удалось вернуть исходный размер фигуры: {e}")


def _restore_backend(backend_name, snap=None):
    """Возвращает заданный backend, перенося на него открытые фигуры."""
    figs = _detach_all_figs()
    if snap is not None:
        # Размер/dpi возвращаем, ПОКА фигура без canvas: при следующем
        # attach канвас запомнит figure._original_dpi = восстановленному dpi
        # (иначе повторный показ на HiDPI-экране умножит уже испорченный dpi).
        _restore_fig_geometry(snap)
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=".*backend switching.*")
        plt.switch_backend(backend_name)
    _reattach_figs(figs)


# ---------- Вписывание окна редактора в экран ----------

def _screen_size():
    """(ширина, высота) экрана; при неудаче — None.

    Сначала Tk (у него честный размер X-экрана), затем УЖЕ запущенный
    QApplication Qt — машина может не иметь tkinter, но иметь QtAgg
    (типичный терминал на машине со Spyder). Свой QApplication не создаём.
    """
    try:
        import tkinter as tk
        try:
            r = tk.Tk()
        except Exception:
            r = None
        if r is not None:
            try:
                return r.winfo_screenwidth(), r.winfo_screenheight()
            finally:
                try:
                    r.destroy()
                except Exception:
                    pass
    except Exception:
        pass
    try:
        from matplotlib.backends.qt_compat import QtWidgets
        app = QtWidgets.QApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        if screen is not None:
            g = screen.availableGeometry()
            return int(g.width()), int(g.height())
    except Exception:
        pass
    return None


def _fit_scale(w_px, h_px, sw, sh, extra_w=16, extra_h=88):
    """
    Коэффициент вписывания окна размером w_px x h_px в экран sw x sh.
    extra_h — запас на заголовок окна и панель задач, extra_w — на рамки.
    """
    if w_px <= 0 or h_px <= 0 or sw <= 0 or sh <= 0:
        return 1.0
    s = min(1.0, (sw - extra_w) / w_px, (sh - extra_h) / h_px)
    return max(0.05, s)


def _shrink_message(w_px, h_px, sw, sh, s, D, D_new):
    print(f"[pycasso] Фигура {round(w_px)}x{round(h_px)} px не влезает в экран "
          f"({sw}x{sh}); в окне редактора показываю с масштабом {s:.0%} "
          f"(dpi {D:.0f} -> {D_new:.0f}). Пропорции рендера при этом НЕ "
          f"меняются (всё масштабируется одинаково), исходные dpi и размер "
          f"будут возвращены после закрытия окна.")


def _shrink_figs_to_screen(figs, extra_h=140):
    """
    Уменьшает dpi фигур так, чтобы окно (figsize * dpi) влезло в экран.

    ЗАЧЕМ: если figsize*dpi больше рабочей области экрана, оконная система
    (или сам Tk через wm maxsize) ОБРЕЗАЕТ окно, <Configure>/resizeEvent
    переписывает fig.set_size_inches() под обрезанный размер — и раскладка
    в редакторе искажается: оси становятся меньше в дюймах при том же dpi,
    текст (заданный в пунктах) выглядит крупнее относительно графика, и
    позиции, выровненные в таком окне, не совпадают с финальным рендером.

    Уменьшение dpi масштабирует ВСЁ (и оси, и текст, и линии) одинаково,
    поэтому пропорции картинки в редакторе точно равны пропорциям финального
    рендера. Сохраняемые позиции (data/axes/points) от dpi не зависят.
    Исходные dpi и размер возвращает _restore_fig_geometry(snap).
    """
    scr = _screen_size()
    if scr is None:
        return
    sw, sh = scr
    for fig in figs:
        try:
            Wf, Hf = (float(v) for v in fig.get_size_inches())
            D = float(fig.get_dpi())
            s = _fit_scale(Wf * D, Hf * D, sw, sh, extra_h=extra_h)
            if s < 0.999:
                fig.set_dpi(D * s)
                _shrink_message(Wf * D, Hf * D, sw, sh, s, D, D * s)
        except Exception:
            continue


# ---------- Выход по Esc из pyplot-окон и страховка размеров ----------

def _connect_once(fig, signal, handler, attr):
    """mpl_connect ОДИН раз на ТЕКУЩИЙ canvas фигуры.

    Метка хранится парой (canvas, cid): после переносов между backend'ами
    canvas заменяется на новый, и подписку надо делать заново — иначе
    обработчик останется на мёртвом canvas'е.
    """
    prev = getattr(fig, attr, None)
    if prev is not None and prev[0] is fig.canvas:
        return
    try:
        cid = fig.canvas.mpl_connect(signal, handler)
        setattr(fig, attr, (fig.canvas, cid))
    except Exception:
        pass


def _bind_escape_to_windows():
    """
    Esc/Enter в pyplot-окнах редактора (backend уже интерактивный:
    обычный терминал, subprocess-режим или запасной путь с переключением
    backend'а). Семантика тикета 04 keyboard-history, согласована с
    bare-редактором: **Esc — отмена** (закрыть окно без записи json;
    артистов откатывает close_event-обработчик _enable_drag_and_save),
    **Enter — сохранить и выйти**. Крестик и plt.close(fig) приходят тем
    же путём close_event БЕЗ метки — это тоже отмена, то есть крестик
    ведёт себя как Esc.

    Оба механизма — взаимно дополняющие, дубликаты исключены метками:
    1) Tk: bind('<Escape>')/bind('<Return>') на сам Toplevel — срабатывает
       независимо от того, на каком виджете фокус (canvas, toolbar), даже
       если канвасу вообще не отдавали фокус.
    2) ЛЮБОЙ GUI-backend (Tk/Qt/wx/gtk): mpl_connect('key_press_event').
       Канвас получает клавиатурный фокус при показе окна (Tk: focus_set()
       в show(); Qt: StrongFocus + setFocus() в менеджере), поэтому Esc
       доходит и там, где bind на Toplevel недоступен — в частности на
       QtAgg, типичном для терминала на машине со Spyder.

    Метка `fig._pycasso_close_save` (True=сохранить, False=отмена)
    ставится на фигуре ДО plt.close: окно закрывается тем же путём, что
    и крестик, а close_event-обработчик различает по метке исход.
    """
    from matplotlib import _pylab_helpers
    for mng in _pylab_helpers.Gcf.get_all_fig_managers():
        fig = mng.canvas.figure

        win = getattr(mng, 'window', None)
        if (win is not None and hasattr(win, 'bind')
                and not getattr(win, '_pycasso_esc_bound', False)):
            try:
                def _esc_tk(event, f=fig):
                    f._pycasso_close_save = False
                    plt.close(f)

                def _enter_tk(event, f=fig):
                    f._pycasso_close_save = True
                    plt.close(f)

                win.bind('<Escape>', _esc_tk)
                win.bind('<Return>', _enter_tk)
                win.bind('<KP_Enter>', _enter_tk)  # Enter на цифровой клавиатуре
                win._pycasso_esc_bound = True
            except Exception:
                pass

        def _on_key(event, f=fig):
            if event.key == 'escape':
                f._pycasso_close_save = False
                plt.close(f)
            elif event.key == 'enter':
                # и обычный Enter, и Enter на цифровой клавиатуре: в мапе
                # matplotlib оба приходят как 'enter'
                f._pycasso_close_save = True
                plt.close(f)

        _connect_once(fig, 'key_press_event', _on_key, '_pycasso_esc_cid')


# совместимость со старыми версиями/тестами
_bind_escape_to_tk_windows = _bind_escape_to_windows


def _bind_history_keys_to_windows():
    """
    Ctrl+Z / Ctrl+Y в pyplot-ветке редактора (тикет 03 keyboard-history):
    backend уже интерактивный (обычный терминал, subprocess-редактор или
    запасной путь). История — общий компонент _editor_history (тикет 01),
    отдельной реализации здесь нет.

    Клавиатура — та же пара механизмов, что и у Esc (§6.6):
    1) Tk: bind на сам Toplevel — срабатывает при любом фокусе.
    2) ЛЮБОЙ GUI-backend (Tk/Qt/wx/gtk): key_press_event на canvas;
       canvas получает фокус при показе окна. В мапе mpl: 'ctrl+z',
       'ctrl+y' (+ 'ctrl+shift+z' — привычный дубль redo).

    Подписка на canvas — только парой (canvas, cid) через _connect_once
    (метка на фигуре): повторный interactive() в том же процессе не
    дублирует обработчики, смена canvas при переносах между backend'ами
    лечится автоматически.
    """
    from matplotlib import _pylab_helpers
    for mng in _pylab_helpers.Gcf.get_all_fig_managers():
        fig = mng.canvas.figure

        win = getattr(mng, 'window', None)
        if (win is not None and hasattr(win, 'bind')
                and not getattr(win, '_pycasso_hist_bound', False)):
            def _mk(handler):
                def _on_tk(event):
                    handler()
                    return 'break'  # не пропускаем событие дальше по bindtags
                return _on_tk

            try:
                win.bind('<Control-z>', _mk(_editor_history.undo))
                win.bind('<Control-y>', _mk(_editor_history.redo))
                win.bind('<Control-Z>', _mk(_editor_history.redo))  # Shift-дубль
                win.bind('<Control-Shift-Z>', _mk(_editor_history.redo))
                win._pycasso_hist_bound = True
            except Exception as e:
                print(f"[pycasso] Ctrl+Z/Ctrl+Y на Tk-окне недоступны "
                      f"({type(e).__name__}: {e}) — остаётся key_press_event.")

        def _on_key(event):
            key = event.key or ''
            if key == 'ctrl+z':
                _editor_history.undo()
            elif key == 'ctrl+y' or key == 'ctrl+shift+z':
                _editor_history.redo()

        _connect_once(fig, 'key_press_event', _on_key, '_pycasso_hist_cid')


def _install_resize_guard(fig):
    """
    Страховка на ЛЮБОМ GUI-backend: если окно всё же оказалось не того
    размера (обрезка оконной системой, тайлинг-WM, HiDPI-пересчёты),
    GUI-backend в resizeEvent переписал бы fig.set_size_inches() по
    фактическому размеру канваса — раскладка в редакторе стала бы
    отличаться от финального рендера. Обработчик resize_event возвращает
    точные дюймы.

    dpi при этом НЕ трогаем: его изменение на показе окна
    (devicePixelRatio у Qt, масштаб Windows у Tk) — равнопропорциональное
    масштабирование всего рендера, а не искажение раскладки.
    """
    try:
        target = tuple(float(v) for v in fig.get_size_inches())
    except Exception:
        return

    def _on_resize(event, f=fig, t=target):
        try:
            cur = tuple(float(v) for v in f.get_size_inches())
            if abs(cur[0] - t[0]) > 0.02 or abs(cur[1] - t[1]) > 0.02:
                f.set_size_inches(t[0], t[1], forward=False)
                if _DEBUG_GEOM:
                    print(f"[pycasso][geom] resize_event: {cur} -> {t}")
        except Exception:
            pass

    _connect_once(fig, 'resize_event', _on_resize, '_pycasso_guard_cid')


def _pin_non_tk_window(mng, scr):
    """
    Фиксация окна НЕ-Tk GUI-backend'а (основной случай — QtAgg, типичный
    для терминала на машине со Spyder; API окна Qt-подобный).

    У Qt на показе окна figure.dpi умножается на devicePixelRatio (HiDPI),
    resizeEvent канваса переписывает размер фигуры, а окно крупнее экрана
    обрезается — раскладка искажается. После старта процесса HiDPI-скейлинг
    Qt отключить нельзя, но можно: уменьшить dpi до вписывания в экран,
    выставить окну точный размер (canvas + toolbar) и запретить его менять
    (setFixedSize — аналог resizable(False, False)), плюс resize-guard.
    """
    fig = mng.canvas.figure
    win = getattr(mng, 'window', None)
    try:
        tb = getattr(mng, 'toolbar', None)
        tb_h = int(tb.sizeHint().height()) if tb is not None else 0
    except Exception:
        tb_h = 0
    try:
        Wf, Hf = (float(v) for v in fig.get_size_inches())
        D = float(fig.get_dpi())
        s = 1.0
        if scr is not None:
            s = _fit_scale(Wf * D, Hf * D, scr[0], scr[1], extra_h=88 + tb_h)
        if s < 0.999:
            fig.set_dpi(D * s)
            _shrink_message(Wf * D, Hf * D, scr[0], scr[1], s, D, D * s)
        dpi_eff = float(fig.get_dpi())
        w = int(round(Wf * dpi_eff))
        h = int(round(Hf * dpi_eff)) + tb_h
        if win is not None:
            try:
                win.resize(w, h)
            except Exception:
                pass
            try:
                win.setFixedSize(w, h)
            except Exception:
                pass
    except Exception:
        pass
    _install_resize_guard(fig)


def _pin_interactive_window_geometry():
    """
    Фиксирует геометрию для случая, когда backend УЖЕ интерактивный
    (subprocess-редактор или обычный запуск из терминала: TkAgg/QtAgg/
    wx/gtk): окно тогда открывает сам plt.show(), а GUI-backend на показе
    окна умеет менять фигуру: Tk на Windows при <Map> умножает fig.dpi на
    масштаб экрана (125/150%), Qt — на devicePixelRatio, при изменении
    размера окна оба перезаписывают figsize, а окно крупнее экрана
    обрезается до рабочей области. Что можно — фиксируем:

    - Tk: отключаем обработчик <Map> (dpi не растёт), запрещаем изменение
      размеров окна и при необходимости уменьшаем dpi, чтобы окно влезло
      в экран без обрезки (пропорции сохраняются);
    - Qt и остальные: то же самое доступными средствами окна
      (resize/setFixedSize — у QMainWindow это работает), плюс
      resize-guard на канвасе;
    - на всякий случай resize-guard ставится и Tk-фигурам.

    Здесь же вешаем выход по Esc на окна (см. _bind_escape_to_windows) —
    на ЛЮБЫХ GUI-backend'ах, не только Tk.
    """
    from matplotlib import _pylab_helpers
    scr = _screen_size()
    for mng in _pylab_helpers.Gcf.get_all_fig_managers():
        canvas = mng.canvas
        fig = canvas.figure
        tkc = getattr(canvas, '_tkcanvas', None)
        if tkc is None:
            _pin_non_tk_window(mng, scr)
            continue
        try:
            tkc.unbind('<Map>')  # FigureCanvasTk._update_device_pixel_ratio
        except Exception:
            pass
        try:
            tb = getattr(mng, 'toolbar', None)
            tb_h = int(tb.winfo_reqheight()) if tb is not None else 0
            Wf, Hf = (float(v) for v in fig.get_size_inches())
            D = float(fig.get_dpi())
            s = 1.0
            if scr is not None:
                s = _fit_scale(Wf * D, Hf * D, scr[0], scr[1],
                               extra_h=88 + tb_h)
            if s < 0.999:
                fig.set_dpi(D * s)
                _shrink_message(Wf * D, Hf * D, scr[0], scr[1], s, D, D * s)
            dpi_eff = float(fig.get_dpi())
            w = int(round(Wf * dpi_eff))
            h = int(round(Hf * dpi_eff) + tb_h)  # + высота toolbar'а
            mng.window.geometry(f"{w}x{h}")
            mng.window.resizable(False, False)
        except Exception:
            pass
        _install_resize_guard(fig)
    _bind_escape_to_windows()


def _install_show_restore(snap):
    """
    После закрытия окна (plt.show с block=True) GUI-backend успел поменять
    dpi и/или размер фигур (HiDPI-масштаб, вписывание в экран). Возвращаем
    исходные значения, чтобы последующие savefig()/рендеры в ЭТОМ же
    запуске шли в исходном размере.

    plt.show оборачивается один раз; при block=False ничего не делаем —
    окно ещё открыто, восстанавливать нельзя (восстановит следующий
    блокирующий show).
    """
    if getattr(plt.show, '_pycasso_restores', False):
        return
    orig_show = plt.show

    def _show_and_restore(*args, **kwargs):
        blocked = kwargs.get('block', not matplotlib.is_interactive())
        try:
            result = orig_show(*args, **kwargs)
        finally:
            if blocked:
                _restore_fig_geometry(snap)
                plt.show = orig_show
        return result

    _show_and_restore._pycasso_restores = True
    plt.show = _show_and_restore


def _run_bare_editor():
    """
    Редактор в СОБСТВЕННОМ окне Tk — основной путь на статичном backend'е
    (Agg, а в Spyder/Jupyter — inline 'module://matplotlib_inline...').

    Почему в этом окне не меняются размер и dpi фигуры (в отличие от
    показа через GUI-backend):
    - backend pyplot вообще не переключается, фигура не переносится между
      canvas'ами;
    - у canvas нет toolbar и не включается device-pixel-ratio (на Windows
      Tk при <Map> умножает fig.dpi на масштаб экрана 125/150%) — dpi не
      меняется вовсе;
    - окно создаётся ровно в пикселях фигуры (figsize * dpi), делается
      неизменяемым и не содержит ничего, кроме canvas, поэтому <Configure>
      возвращает те же дюймы — figsize тоже не меняется. Относительные
      размеры всех объектов в окне редактора точно такие же, как при
      финальном построении.

    Если figsize * dpi БОЛЬШЕ экрана, окно неизбежно обрежется оконной
    системой и раскладка исказится. Поэтому в этом случае fig.dpi временно
    уменьшается на коэффициент вписывания: картинка в редакторе — точный
    уменьшенный аналог финального рендера (все пропорции совпадают),
    а исходные dpi/размер возвращаются после закрытия окна из снимка.

    Выход (тикет 02 keyboard-history): **Enter — сохранить и выйти**
    (json пишется, как при закрытии раньше), **Esc или крестик окна —
    отмена**: json не пишется, а позиции/кончики/размеры всех артистов
    возвращаются к состоянию на момент открытия редактора (снимок на
    входе). Esc вешается через bind_all, поэтому срабатывает, где бы ни
    был фокус. Автозакрытие _PYCASSO_AUTOCLOSE_MS эквивалентно Enter.

    Возвращает True, если окно реально отработало.
    """
    try:
        import tkinter as tk
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    except Exception as e:
        print(f"[pycasso] Tk недоступен ({type(e).__name__}: {e}) — "
              f"использую запасной путь с переключением backend.")
        return False

    # Фигуры, на которых лежат наши подписи и/или редактируемые врезки.
    figs = _editable_figs()
    if not figs:
        return False

    snap = _snapshot_figs(figs)

    try:
        root = tk.Tk()
    except Exception as e:
        print(f"[pycasso] Не удалось открыть Tk-окно ({type(e).__name__}: {e}) — "
              f"использую запасной путь с переключением backend.")
        return False

    # Как и сам matplotlib при показе окна: если GUI ещё не запущен,
    # включаем DPI-awareness (Windows), чтобы окно на экранах с масштабом
    # 125/150% было чётким и занимало ровно figsize*dpi физических пикселей.
    try:
        from matplotlib import cbook as _cbook
        if _cbook._get_running_interactive_framework() is None:
            _cbook._setup_new_guiapp()
            from matplotlib import _c_internal_utils
            _c_internal_utils.Win32_SetProcessDpiAwareness_max()
    except Exception:
        pass

    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()

    windows = []   # (fig, win, ожидаемые px, целевые figsize/dpi)
    for i, fig in enumerate(figs):
        Wf, Hf = (float(v) for v in fig.get_size_inches())
        D = float(fig.get_dpi())
        # Вписываем окно в экран: при нехватке места временно уменьшаем dpi
        # (пропорции рендера не меняются, исходные значения вернёт snap).
        s = _fit_scale(Wf * D, Hf * D, sw, sh)
        if s < 0.999:
            fig.set_dpi(D * s)
            _shrink_message(Wf * D, Hf * D, sw, sh, s, D, D * s)
        dpi_eff = float(fig.get_dpi())
        w_px, h_px = Wf * dpi_eff, Hf * dpi_eff

        win = root if i == 0 else tk.Toplevel(master=root)
        canvas = FigureCanvasTkAgg(fig, master=win)
        # 1) Отключаем умножение fig.dpi на масштаб экрана (Windows).
        try:
            canvas._tkcanvas.unbind('<Map>')
        except Exception:
            pass
        # 2) Окно ровно в пикселях фигуры: figsize * dpi, без toolbar и
        #    полей — тогда <Configure> вернёт те же дюймы.
        win.resizable(False, False)
        canvas.get_tk_widget().pack(fill='both', expand=True)
        ew, eh = int(round(w_px)), int(round(h_px))
        try:  # центрируем окно на экране
            win.update_idletasks()
            x = max(0, (win.winfo_screenwidth() - ew) // 2)
            y = max(0, (win.winfo_screenheight() - eh) // 3)
            win.geometry(f"{ew}x{eh}+{x}+{y}")
        except Exception:
            win.geometry(f"{ew}x{eh}")
        canvas.draw_idle()
        windows.append((fig, win, ew, eh, Wf, Hf, dpi_eff))

    root.title("pycasso: перетащите подписи/врезки; Enter — сохранить, "
               "Esc — отмена")

    # Контроллеры выделения — ДО enable_dragging: их обработчик нажатия
    # должен срабатывать раньше обычного drag (см. _SelectionController).
    controllers = _selection_controllers(figs)

    # Снимок состояния артистов ДО включения drag (тикет 02): выход по
    # Esc/крестику = отмена — ни одна правка этой сессии не должна
    # остаться ни в json, ни на артистах (иначе «протечёт» в последующий
    # savefig() того же процесса). Полная атомарность: восстановление
    # позиций, кончиков, размеров и сопутствующих атрибутов. Функции
    # снимка — общие с pyplot-веткой (тикет 04), не дубликат.
    artist_snapshot = _snapshot_annotation_state()

    for ann, _k in _state['annotations']:
        ann.enable_dragging()

    closed = [False]
    pending_afters = []  # id after-таймеров, отменяемых при закрытии

    def on_close(save=True):
        """save=True — Enter/автозакрытие (json пишется); save=False —
        Esc/крестик (отмена: состояние артистов возвращается из снимка)."""
        if closed[0]:
            return
        closed[0] = True
        if save:
            _save_positions()
        else:
            _restore_annotation_state(artist_snapshot)
        for ann, _k in _state['annotations']:
            ann.disable_dragging()
        # рамки выделения — временные artists: снимаем их при закрытии
        for c in controllers:
            c.disconnect()
        # Отменяем свои after-таймеры: если окно закрыли раньше их срабатывания,
        # «висячий» after-скрипт после destroy() даёт в консоли шум вида
        # «invalid command name ..._check_geometry».
        for tid in pending_afters:
            try:
                root.after_cancel(tid)
            except Exception:
                pass
        root.quit()

    # Крестик окна — отмена, как Esc (тикет 02).
    root.protocol("WM_DELETE_WINDOW", lambda: on_close(save=False))
    for _fig, win, *_ in windows[1:]:
        win.protocol("WM_DELETE_WINDOW", lambda: on_close(save=False))

    # Esc — отмена (без сохранения), Enter — выход с сохранением.
    # bind_all ловит клавишу на уровне приложения, поэтому срабатывает,
    # где бы ни был фокус (canvas, toolbar, другое окно).
    # on_close() защищён флагом closed — повторные Esc/Enter/крестик
    # безвредны.
    def _on_escape(event=None):
        on_close(save=False)
        return 'break'  # не пропускаем событие дальше по цепочке bindtags

    def _on_enter(event=None):
        on_close(save=True)
        return 'break'

    root.bind_all('<Escape>', _on_escape)
    root.bind_all('<Return>', _on_enter)
    root.bind_all('<KP_Enter>', _on_enter)  # Enter на цифровой клавиатуре

    print("[pycasso] Редактор: перетащите подписи (и кончики стрелок) или "
          "врезку — за её тело; "
          "выделение рамкой, угловые квадраты — размер (у врезки — "
          "свободно, Shift — пропорционально; минимум 5% осей), "
          "Ctrl+клик — мультивыделение. "
          "Enter — сохранить и выйти, Esc/крестик — отмена без сохранения.")

    # История действий и Ctrl+Z / Ctrl+Y (тикет 01 keyboard-history).
    # bind_all — уровень приложения, как у Esc: срабатывает при любом фокусе.
    # Пустая история — безвредна: undo/redo просто ничего не делают.
    _editor_history.reset()

    def _on_undo(event=None):
        _editor_history.undo()
        return 'break'

    def _on_redo(event=None):
        _editor_history.redo()
        return 'break'

    root.bind_all('<Control-z>', _on_undo)
    root.bind_all('<Control-Z>', _on_redo)        # Shift-дубль (паритет
    root.bind_all('<Control-Shift-Z>', _on_redo)  # с pyplot-веткой)
    root.bind_all('<Control-y>', _on_redo)

    def _check_geometry():
        """Страховка: если окно всё-таки было обрезано/сдвинуто системой,
        возвращаем ему точный размер и фигуре — точные дюймы и dpi."""
        if closed[0]:
            return  # окно уже закрывается — трогать виджеты нельзя
        for fig, win, ew, eh, Wf, Hf, dpi_eff in windows:
            try:
                cw, ch = fig.canvas.get_width_height()
                if abs(cw - ew) > 2 or abs(ch - eh) > 2:
                    win.geometry(f"{ew}x{eh}")
                    fig.set_size_inches(Wf, Hf, forward=False)
                    fig.set_dpi(dpi_eff)
                    if _DEBUG_GEOM:
                        print(f"[pycasso][geom] окно было {cw}x{ch}, вернул {ew}x{eh}")
            except Exception:
                continue
            if _DEBUG_GEOM:
                print(f"[pycasso][geom] figsize="
                      f"{tuple(round(v, 4) for v in fig.get_size_inches())} "
                      f"dpi={fig.get_dpi()} canvas={fig.canvas.get_width_height()}")

    pending_afters.append(root.after(500, _check_geometry))
    if _AUTOCLOSE_MS > 0:
        # Автозакрытие эквивалентно Enter (сохранение): иначе все
        # автотесты, где закрытие = запись json, потеряли бы проверку.
        pending_afters.append(
            root.after(int(_AUTOCLOSE_MS), lambda: on_close(save=True)))

    root.mainloop()
    try:
        root.destroy()
    except Exception:
        pass

    # История undo/redo не переживает окно редактора (тикет 02).
    _editor_history.reset()

    # Возвращаем фигурам canvas ИСХОДНОГО backend (он не переключался):
    # последующие plt.show()/сохранение картинки работают как обычно.
    _reattach_figs(figs)
    # Возвращаем исходные размер и dpi (в т.ч. отменяем вписывание в экран).
    _restore_fig_geometry(snap)
    return True


def interactive(show_now=False):
    """
    Включает интерактивный редактор аннотаций, текстов и врезок
    (всё, что создано через pycasso.annotate и pycasso.text).

    1. На статичном backend'е (Agg, а в Spyder/Jupyter — inline
       'module://matplotlib_inline.backend_inline') открывается СОБСТВЕННОЕ
       окно редактора на Tk: оно создаётся ровно в пикселях фигуры
       (figsize * dpi), без toolbar и без HiDPI-пересчётов, поэтому и в
       окне редактора размер и dpi фигуры не меняются — относительные
       размеры всех объектов такие же, как при финальном построении.
       Если фигура крупнее экрана, dpi временно уменьшается на коэффициент
       вписывания: окно целиком помещается на экран и показывает ТОЧНЫЕ
       пропорции финального рендера (а не обрезанную раскладку), исходные
       dpi и размер возвращаются после закрытия. Backend pyplot при этом
       не переключается вовсе. subprocess не используется, поэтому в Spyder
       всё работает без изменения его настроек. После закрытия окна (крестик
       или клавиша Esc) — ОТМЕНА (только bare-редактор; pyplot-ветка и
       subprocess-редактор по-прежнему сохраняют): json не пишется,
       состояние артистов возвращается к моменту открытия редактора.
       Enter — сохранение (автозакрытие _PYCASSO_AUTOCLOSE_MS
       равнозначно Enter); фигуре в любом случае возвращается canvas
       исходного backend'а.

    2. Если Tk недоступен — запасной путь: переключение backend'а на
       интерактивный в текущем процессе (plt.switch_backend), окно
       открывает plt.show(); после закрытия позиции сохраняются и фигурам
       возвращаются исходные размер/dpi/backend.

    3. Если и это не удалось (конфликт Qt-библиотек и т.п.) — перезапуск
       скрипта в subprocess.

    4. Внутри subprocess-редактора (_PYCASSO_INTERACTIVE=1) или на уже
       интерактивном backend'е (обычный терминал: TkAgg/QtAgg/wx/gtk) —
       просто включает drag и фиксирует геометрию окна: dpi вписывается
       в экран (иначе окно обрежется и раскладка исказится), окно делается
       неизменяемым (Tk: geometry+resizable, Qt: setFixedSize), а
       resize-event возвращает фигуре точные дюймы, если оконная система
       всё же изменила канвас. Окно показывает последующий plt.show()
       из скрипта (или show_now=True). Семантика закрытия — как в
       bare-редакторе (тикет 04): Enter — сохранить и выйти, Esc или
       крестик — отмена (json не пишется, артисты возвращаются к
       состоянию на входе в редактор) на ЛЮБОМ GUI-backend'е (Tk:
       bind на Toplevel, остальные — key_press_event). В
       subprocess-режиме откат происходит в дочернем процессе, поэтому
       родитель после его завершения просто не находит новых позиций. После
       закрытия окна фигурам возвращаются исходные размер и dpi, чтобы
       последующие savefig() в этом же запуске шли в исходном размере.
    """
    # Уже в редакторе (subprocess) или backend уже интерактивный:
    if _INTERACTIVE_MODE or not _is_static_backend():
        figs = _editable_figs()
        snap = _snapshot_figs(figs)
        _pin_interactive_window_geometry()
        _enable_drag_and_save()
        if show_now:
            try:
                plt.show(block=True)
            finally:
                _restore_fig_geometry(snap)
        else:
            _install_show_restore(snap)
        return

    if not _has_editable():
        print("[pycasso] Нет аннотаций/текста и врезок для редактирования")
        return

    # Основной путь: собственное окно редактора с точными размером и dpi.
    try:
        if _run_bare_editor():
            return
    except Exception as e:
        print(f"[pycasso] Собственное окно редактора не сработало "
              f"({type(e).__name__}: {e}); пробую запасной путь.")

    backend = _pick_interactive_backend()
    if backend is None:
        print("[pycasso] Не найден интерактивный backend "
              "(tkinter / PyQt / PySide / wx). Установите любой из них.")
        return

    original_backend = matplotlib.get_backend()
    if original_backend.lower().startswith('module://'):
        how = f"inline-бэкенд Spyder/Jupyter ({original_backend})"
    else:
        how = f"статичный backend ({original_backend})"
    print(f"[pycasso] Обнаружен {how}; переключаюсь на {backend} в этом же процессе…")

    # Снимаем фигуры с pyplot, чтобы switch_backend их не закрыл (mpl 3.9)
    # и не бросил их на старом canvas (mpl 3.10), и запоминаем точные
    # размеры/dpi: реальный GUI-редактор (Qt/Tk) при показе окна сам их меняет.
    figs = _detach_all_figs()
    snap = _snapshot_figs(figs)
    # Окно редактора должно влезть в экран без обрезки (иначе раскладка
    # исказится): при необходимости временно уменьшаем dpi (см. выше);
    # исходные значения вернёт _restore_backend(..., snap).
    _shrink_figs_to_screen(figs)
    try:
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*backend switching.*")
            plt.switch_backend(backend)
    except Exception as e:
        _restore_fig_geometry(snap)
        _reattach_figs(figs)  # откат: фигуры остаются на исходном backend
        print(f"[pycasso] Не удалось переключить backend "
              f"({type(e).__name__}: {e}); пробую subprocess-режим.")
        _run_editor_subprocess(backend)
        return
    _reattach_figs(figs)

    if not _annotations_figs_registered():
        print("[pycasso] Не удалось перенести фигуру с аннотациями на "
              f"{backend}; возвращаю исходный backend и пробую subprocess.")
        try:
            _restore_backend(original_backend, snap)
        except Exception as e:
            print(f"[pycasso] Не удалось вернуть исходный backend: {e}")
        _run_editor_subprocess(backend)
        return

    try:
        _enable_drag_and_save()
        _bind_escape_to_windows()  # выход по Esc и в запасном пути
        plt.show(block=True)  # блокирует, пока не закроют окно редактора
    finally:
        try:
            # окно редактора закрыто: фигура осталась без менеджера —
            # возвращаем исходный backend, снова регистрируем фигуру в pyplot
            # и восстанавливаем исходные размер/dpi (GUI их подправлял):
            _restore_backend(original_backend, snap)
        except Exception as e:
            print(f"[pycasso] Не удалось вернуть исходный backend: {e}")
