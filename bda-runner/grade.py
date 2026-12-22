"""제2유형 「제출」 채점: 실행 폴더에 만들어진 result.csv를 실제 시험 규칙대로 살펴보고 평가지표를 계산한다.

쓰는 법: python grade.py <실행 폴더> <정답 CSV> <정답 칼럼> <지표> <평가용 행 수>
결과는 JSON 한 줄로 출력한다.
"""
import json
import os
import sys


def main():
    run_dir, ans_path, target, metric, n_test = sys.argv[1:6]
    n_test = int(n_test)
    out = {"exists": False, "n_test": n_test}
    others = sorted(f for f in os.listdir(run_dir) if f.lower().endswith(".csv") and f != "result.csv")
    out["other_csv"] = others[:5]
    path = os.path.join(run_dir, "result.csv")
    if os.path.isfile(path):
        out["exists"] = True
        out["used"] = "result.csv"
    elif len(others) == 1:          # 다른 이름으로 저장한 경우: 감점 대상이지만 그 파일로 채점은 해 본다
        path = os.path.join(run_dir, others[0])
        out["used"] = others[0]
    else:
        nested = []                     # 폴더 안에 저장한 경우를 따로 알려 준다(디렉토리 지정 불가)
        for root, dirs, files in os.walk(run_dir):
            dirs[:] = [d for d in dirs if not (root == run_dir and d == "data")]
            if root != run_dir:
                nested += [os.path.relpath(os.path.join(root, f), run_dir) for f in files if f.lower().endswith(".csv")]
        out["nested_csv"] = sorted(nested)[:5]
        print(json.dumps(out, ensure_ascii=False))
        return

    import numpy as np
    import pandas as pd

    try:
        res = pd.read_csv(path)
    except Exception as e:      # noqa: BLE001
        out["error"] = "파일을 읽지 못했습니다(%s)." % type(e).__name__
        print(json.dumps(out, ensure_ascii=False))
        return
    out["columns"] = [str(c) for c in res.columns][:8]
    out["n_cols"] = int(res.shape[1])
    out["n_rows"] = int(res.shape[0])
    out["col_ok"] = "pred" in res.columns
    out["one_col"] = res.shape[1] == 1
    out["rows_ok"] = res.shape[0] == n_test
    out["head"] = res.head(3).astype(str).values.tolist()
    if res.shape[1] == 0 or not out["rows_ok"]:
        print(json.dumps(out, ensure_ascii=False))
        return
    col = "pred" if out["col_ok"] else res.columns[0] if out["one_col"] else res.columns[-1]
    out["scored_col"] = str(col)
    pred = res[col]
    ans = pd.read_csv(ans_path)[target]
    try:
        if pred.isna().any():
            raise ValueError("예측값에 빈 값(NaN)이 있습니다.")
        if metric == "f1_macro":
            from sklearn.metrics import f1_score
            value = f1_score(ans.astype(str), pred.astype(str), average="macro")
        else:
            p = pd.to_numeric(pred, errors="coerce").astype(float).values
            if np.isnan(p).any():
                raise ValueError("예측값에 숫자가 아닌 값이 있습니다. 이 문제는 숫자를 예측해야 합니다.")
            y = ans.astype(float).values
            if metric == "rmse":
                value = np.sqrt(np.mean((y - p) ** 2))
            elif metric == "mae":
                value = np.mean(np.abs(y - p))
            elif metric == "rmsle":
                if (p < 0).any():
                    raise ValueError("음수 예측값이 있어 RMSLE를 계산할 수 없습니다.")
                value = np.sqrt(np.mean((np.log1p(p) - np.log1p(y)) ** 2))
            elif metric == "roc_auc":
                from sklearn.metrics import roc_auc_score
                value = roc_auc_score(y, p)
            else:
                raise ValueError("모르는 지표입니다.")
        out["value"] = round(float(value), 4)
    except ValueError as e:
        out["error"] = str(e)[:200]
    except Exception as e:      # noqa: BLE001
        out["error"] = "지표를 계산하지 못했습니다(%s). 예측값의 형태를 확인하세요." % type(e).__name__
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
