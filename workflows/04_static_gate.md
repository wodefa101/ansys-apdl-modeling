# 门 4：静力门（最重要，不过不进动力）

**输入**：生成好的宏
**输出**：`ERR_W`、`UY_MID`、`RF_SUMY`、`W_TOTAL` 四个数 + 一句结论

## 步骤

```bash
python3 scripts/run_ansys.py run/<case>/run.mac --dry-run     # 先看命令
python3 scripts/run_ansys.py run/<case>/run.mac -np 4 -m 8192
```

`02_static.mac` 已内置对账：对**全部约束点**（含串顶）累加竖向支反力，与 `W_TOTAL` 比。

## 判据

| 项 | 判据 | 不过说明什么 |
|---|---|---|
| `ERR_W` | < 1% | 约束漏了、质量没算全、或节点力与单元自重重复计 |
| 垂度 | 与图上标注差 < 2% | 初张力与几何不自洽（回门 2 改 ΔT） |
| 位移量级 | 与档距同量级（不是 1e6、也不是 0） | 单位混用或约束过强 |
| 报 ERROR 但收敛 | 必须核支反力 + 刚体位移 | 不能因为"收敛了"就当基准 |

## 卡住转哪

- `ERR_W` 大 → 数一遍约束点，逐个 `*GET,...,F,Y` 看是谁没对上
- 报 `displacement limit` 却收敛 → `references/solution-control.md` §3 三步核查
- 位移几乎为 0 → 约束把整个结构固死了（中间支点误固定导线节点）

## 禁止

- 用"结果看起来合理"替代 `ERR_W`
- 静力没过就开瞬态
