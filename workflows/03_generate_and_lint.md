# 门 3：生成与静态检查

**输入**：通过门 2 的 `spec.json`
**输出**：`params.mac` / `01_model.mac` / `02_static.mac` / `03_transient.mac` / `04_post.mac` / `run.mac` / `provenance.json`

## 步骤

```bash
python3 scripts/gen_apdl.py spec.json -o run/<case> --check
```

然后**人工抽看四段**（生成器写得对不代表它按你的意图写）：

1. 单元与截面段：`ET,1,LINK180` 后是否有 `SECTYPE,1,LINK` + `SECDATA` + `SECNUM,1`
2. 约束段：耐张端三向固定；中间支点有串时**只固定串顶**，导线节点不约束
3. 覆冰段：`MASS21` + `R,<i>,m,m,m`，端点节点是否取了半份
4. 卸载段：`CMSEL,S,E_ICE` + `ESEL,R,CENT,X,..` + `EKILL,ALL` + `ALLSEL`

## 检查点

| 检查 | 判据 |
|---|---|
| lint | 0 ERROR（中文注释的 WARN 可接受） |
| 规模 | 节点数 ≈ Σ(跨长/dx)+1；总重与 `model_check` 的质量对账一致 |
| 路径 | 运行目录纯 ASCII、无空格 |
| 入口 | `run.mac` 只含 `*USE`，不含模型正文 |

## 卡住转哪

- lint 报 `LINK180 的截面积要用 SECTYPE` → 说明有人手改回了 `R,AREA`
- 规模与预期差很多 → 看 `dx` 能否整除档距
- 想改建模方式（加塔、加斜拉） → 改 `01_model.mac`，同时在 case 目录留一份 `README` 说明改了什么
