"""문제마다 구글 코랩 노트(.ipynb)를 만든다: 안내·문제 → 데이터 준비 칸 → 코딩 영역 칸 → (제2유형) 채점 칸.
쓰는 법: python build_colab.py <problems.json> <출력 폴더> <데이터가 들어 있는 커밋 SHA>
"""
import json, os, sys

src, out, sha = sys.argv[1:4]
J = json.load(open(src, encoding="utf-8"))
BASE = f"https://raw.githubusercontent.com/jeongsuho/safetymodel/{sha}/bda-runner/web/data/"
CIRCLED = "①②③④⑤⑥⑦⑧⑨"
KIND = {1: "제1유형 (10점)", 2: "제2유형 (40점)", 3: "제3유형 (15점)"}
os.makedirs(out, exist_ok=True)


def md(text):
    return {"cell_type": "markdown", "metadata": {}, "source": text.splitlines(keepends=True)}


def code(text):
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [], "source": text.splitlines(keepends=True)}


for p in J["problems"]:
    lines = [f"# 세트 {p['set']} · {p['no']:02d}번 · {KIND[p['kind']]}", f"## {p['title']}", "",
             "**쓰는 법**", "",
             "1. 바로 아래 **데이터 준비** 칸을 한 번 실행합니다(칸 왼쪽의 ▶). \"Google에서 작성하지 않은 노트\"라는 경고가 나오면 **무시하고 실행**을 누릅니다.",
             "2. **코딩 영역** 칸에 코드를 쓰고 실행합니다. 시험처럼 한 칸에 전부 쓰고, 보고 싶은 값은 `print()`로 감쌉니다.",
             "3. 답은 현황판으로 돌아가 **답안 제출** 칸에 넣어 채점합니다. 풀이와 모범 코드도 현황판에 있습니다." if p["kind"] != 2 else
             "3. `result.csv`를 만든 다음 맨 아래 **채점** 칸을 실행해 점수를 보고, 현황판의 **내 점수** 칸에 넣습니다. 풀이와 모범 코드는 현황판에 있습니다.",
             "",
             "이 노트는 임시 사본입니다. 닫으면 쓴 코드가 사라집니다. 남기려면 현황판의 코딩 영역에 붙여 넣거나, 메뉴에서 **Drive에 사본 저장**을 누르세요. 데이터는 모두 연습용으로 만든 가상 값입니다.",
             "", "---", "", "### 문제", ""]
    for para in p["stem"].split("\n"):
        if para.strip():
            lines += [para.strip(), ""]
    for i, s in enumerate(p["steps"]):
        lines += [f"**{CIRCLED[i]}** {s}", ""]
    for i, s in enumerate(p["subs"], 1):
        lines += [f"**소문항 {i}** {s['q']}  ", f"☞ 【제출 형식】 {s['fmt']}", ""]
    if p["kind"] == 2:
        lines += ["**【제출 형식】**", ""] + [f"- {s}" for s in p["submit"]] + [""]
    cells = [md("\n".join(lines))]
    files = ", ".join(json.dumps(f) for f in p["files"])
    cells.append(code(
        "# 데이터 준비: 이 칸을 먼저 한 번 실행하세요. 연습용 파일을 data 폴더에 받습니다.\n"
        "import os, urllib.request\n"
        f'BASE = "{BASE}"\n'
        'os.makedirs("data", exist_ok=True)\n'
        f"for name in [{files}]:\n"
        '    urllib.request.urlretrieve(BASE + name, "data/" + name)\n'
        'print("준비 끝:", sorted(os.listdir("data")))\n'))
    cells.append(md("### 코딩 영역\n\n아래 칸에 코드를 씁니다. 시험의 기본 코드와 같은 모양으로 시작합니다."))
    cells.append(code(p["starter"].rstrip("\n") + "\n"))
    if p["kind"] == 2:
        g = p["grade_code"].replace(f'"data/{p["answer_file"]}"', '"_answer.csv"')
        assert '"_answer.csv"' in g
        g = g.replace("import numpy as np\n", "import numpy as np\nimport urllib.request\n\n"
                      f'urllib.request.urlretrieve(BASE + "{p["answer_file"]}", "_answer.csv")   # 숨겨 둔 정답을 이때 받는다\n', 1)
        cells.append(md("### 채점\n\n위 코드를 실행해 `result.csv`를 만든 다음 아래 칸을 실행합니다. 시험에는 없는 과정입니다. "
                        f"이 현황판의 자체 기준은 **{p['metric']} {p['pass_at']} {'이하' if p['better'] == 'low' else '이상'}**입니다."))
        cells.append(code(g.rstrip("\n") + "\n"))
    nb = {"nbformat": 4, "nbformat_minor": 5,
          "metadata": {"colab": {"provenance": [], "name": f"빅분기 실기 {p['no']:02d}번"},
                       "kernelspec": {"name": "python3", "display_name": "Python 3"}, "language_info": {"name": "python"}},
          "cells": cells}
    for i, c in enumerate(nb["cells"]):
        c["id"] = f"p{p['no']:02d}c{i}"
    with open(os.path.join(out, f"p{p['no']:02d}.ipynb"), "w", encoding="utf-8") as f:
        json.dump(nb, f, ensure_ascii=False, indent=1)
        f.write("\n")
print(len(J["problems"]), "개 노트 →", out)
