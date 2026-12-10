# -*- coding: utf-8 -*-
"""Раннер тестов pycasso.

Каждый тест — отдельный процесс в собственной tmp-папке (артефакты
t*.json/t*.png не засоряют проект), таймаут 240 c на тест. В конце —
сводка PASS/FAIL/SKIP; код возврата 0 ⇔ ни одного FAIL.

Запуск (из любого каталога):
    python tests/run_all.py

Правила SKIP — по фактическим возможностям среды, а не по желанию:
    - не импортируется tkinter / не открывается Tk-окно (например, нет
      DISPLAY на Linux) — вся Tk-группа;
    - нет ни одного Qt-биндинга (PyQt5/PyQt6/PySide6/PySide2) — оба
      Qt-теста (test_qt_terminal, test_qt_show_e2e);
    - нет matplotlib_inline — test_inline_backend (имитация Spyder).

Отдельный тест можно запускать и без раннера:
    python tests/test_arrow_tip.py
— но тогда его артефакты (t*.json) появятся в текущем каталоге.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TIMEOUT_S = 240


def _have_tk_window():
    """Tk доступен И окно реально открывается (на Linux без DISPLAY — нет)."""
    try:
        import tkinter
        root = tkinter.Tk()
        root.destroy()
        return True
    except Exception:
        return False


def _have_module(name):
    try:
        __import__(name)
        return True
    except ImportError:
        return False


def _have_qt():
    return any(_have_module(m)
               for m in ('PyQt5', 'PyQt6', 'PySide6', 'PySide2'))


def _build_plan():
    """[(файл, требование), ...]: True — запуск, строка — причина SKIP."""
    tk = _have_tk_window()
    qt = _have_qt()
    inline = _have_module('matplotlib_inline')
    no_tk = 'нет tkinter/Tk-окна (DISPLAY?)'
    return [
        # --- полностью без окон ---
        ('test_arrow_tip.py', True),
        ('test_backend_detection.py', True),
        ('test_selection_resize.py', True),
        ('test_json_size_persistence.py', True),
        ('test_inset_axes_api.py', True),
        ('test_inset_drag.py', True),
        ('test_inset_resize.py', True),
        ('test_undo_redo.py', True),
        # --- нужен Tk (окно редактора/TkAgg; тесты закрывают его сами) ---
        ('test_bare_editor_geom.py', tk or no_tk),
        ('test_bare_editor_drag.py', tk or no_tk),
        ('test_bare_editor_escape.py', tk or no_tk),
        ('test_inset_drag_bare.py', tk or no_tk),
        ('test_inset_drag_tkagg.py', tk or no_tk),
        ('test_subprocess_inset.py', tk or no_tk),
        ('test_inline_backend.py', (tk and inline)
            or 'нет Tk и/или matplotlib_inline'),
        ('test_fallback_backend.py', tk or no_tk),
        ('test_escape_pinned_tkagg.py', tk or no_tk),
        ('test_figure_and_ax.py', tk or no_tk),
        ('test_figure_dpi500.py', tk or no_tk),
        ('test_oversized_fig.py', tk or no_tk),
        ('test_tk_terminal_show.py', tk or no_tk),
        ('test_pyplot_undo_redo.py', tk or no_tk),
        ('test_subprocess_esc_enter.py', tk or no_tk),
        # --- нужен Qt ---
        ('test_qt_terminal.py', qt or 'нет PyQt/PySide'),
        ('test_qt_show_e2e.py', qt or 'нет PyQt/PySide'),
        ('test_pyplot_undo_redo_qt.py', qt or 'нет PyQt/PySide'),
    ]


def main():
    plan = _build_plan()
    env = dict(os.environ)
    # Читаемый русский вывод тестов в любом терминале.
    env.setdefault('PYTHONIOENCODING', 'utf-8')

    print('Python %s | тестов в плане: %d' %
          (sys.version.split()[0], len(plan)))
    results = []
    for name, req in plan:
        path = os.path.join(HERE, name)
        if not os.path.exists(path):
            results.append((name, 'SKIP', 'файл не найден'))
            print('SKIP %-28s файл не найден' % name)
            continue
        if req is not True:
            results.append((name, 'SKIP', str(req)))
            print('SKIP %-28s %s' % (name, req))
            continue

        tmp = tempfile.mkdtemp(prefix='pycasso_%s_' % name[:-3])
        out = ''
        status, detail = 'PASS', ''
        try:
            proc = subprocess.run(
                [sys.executable, path], cwd=tmp, env=env,
                timeout=TIMEOUT_S,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            )
            out = proc.stdout.decode('utf-8', errors='replace')
            if proc.returncode != 0:
                status, detail = 'FAIL', 'код возврата %d' % proc.returncode
        except subprocess.TimeoutExpired:
            status, detail = 'FAIL', 'таймаут %d c, процесс убит' % TIMEOUT_S

        if status == 'PASS':
            shutil.rmtree(tmp, ignore_errors=True)
            print('PASS %-28s' % name)
        else:
            # tmp-папку НЕ удаляем: там артефакты упавшего теста + его вывод.
            try:
                with open(os.path.join(tmp, '_output.txt'), 'w',
                          encoding='utf-8') as f:
                    f.write(out)
            except Exception:
                # не смогли сохранить в файл — печатаем вывод целиком здесь
                print('     (вывод упавшего теста не сохранился в файл:)')
                print(out)
            tail = [ln for ln in out.strip().splitlines() if ln.strip()]
            hint = tail[-1] if tail else detail
            print('FAIL %-28s %s' % (name, hint))
            print('     артефакты и вывод: %s' % tmp)
        results.append((name, status, detail))

    n_pass = sum(1 for _, s, _ in results if s == 'PASS')
    n_fail = sum(1 for _, s, _ in results if s == 'FAIL')
    n_skip = sum(1 for _, s, _ in results if s == 'SKIP')
    print()
    print('PASS %d / FAIL %d / SKIP %d' % (n_pass, n_fail, n_skip))
    sys.exit(1 if n_fail else 0)


if __name__ == '__main__':
    main()
