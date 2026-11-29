# 园林石板铺装色阶混批

石材验收入库员使用本工程处理到货石板。模型输出色阶偏离（分），再结合现场证据决定本班资源去向。

## 运行

```sh
docker compose up --build -d
docker compose exec -T app pytest -q
docker compose exec -T app python -m stone_match.cli audit
docker compose exec -T app python -m stone_match.cli preview
docker compose exec -T app python -m stone_match.cli export
```

工作台位于 `http://127.0.0.1:21812/`。 接口说明见 `/docs`。Docker 以外可安装 `requirements.txt` 并设置 `PYTHONPATH=src`。不联网下载模型或样本。演练样本由确定性程序合成，与任何真实客户、资产和生产记录无关。

## 交班

- 异常料单独隔离。
- 常规外观色差仍必须受最小施工用量和厚度公差约束。
- 更换测量仪的作业区须先在模型审核页出具复机判定：对照板按板号分为校准与验收两组，证据足够的读数范围恢复自动判级，其余范围继续复测。已出具的判定不可改写，可按当时证据复现。
- 在预览中检查复核卡、模型留出验证和已安排数量。签发须传该预览指纹以及当前签发指纹。重复签发回读原凭证，旧版本与并行写入发生冲突时保留最新记录。
- `GET /api/profile` 查看隔离记录，`GET /api/model/audit` 查看训练与留出验证，`GET /api/tickets/{ticket}` 回查观测源。`GET /api/plan` 预览，`POST /api/plan/issue` 签发。`GET /api/export` 下载清单，`GET /api/compare?capacity=0` 回读额度变更在各区域的调入调出。单据依据显示测量扰动对预测的影响。
- `POST /api/recalibration/{zone}/determine` 出具复机判定，`GET /api/recalibration/determinations` 查看判定历史，`GET /api/recalibration/determinations/{fingerprint}/replay` 按当时证据复现判定。CLI 对应子命令为 `recalibration`、`determine`、`determinations`、`determination`。

[业务契约](docs/SPEC.md) · [模块与测试](docs/DEPTH.md) · [交班与回放](docs/OPERATIONS.md)
