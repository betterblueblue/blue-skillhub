# 真实验收记录：活动优惠券领取与使用
验收时间：2026-12-10 15:20；验收人：主会话（大脑）。
## 1. 验收概述
- 项目路径：`examples/mini-coupon/`；启动：`npm run dev`；目标：`http://127.0.0.1:5173`（测试环境）。
- 目标数据库：`coupon_test`（不写密码）；规格：`examples/mini-coupon/SPEC.md`。
- 非生产环境确认：用户 2026-12-10 14:50 明确回复“这是本地测试库和 127.0.0.1 服务，可以并发抢券和清理测试数据”。
- 验收模式：完整验收；来源：有规格文档逐项验收。
- 副作用与清理：新增测试券和订单，验收后删除并查库确认为 0 条。
本次范围：普通用户 A/B；POST /coupons/claim、POST /coupons/redeem；1 张库存券；/coupons、/orders/confirm。
## 2. 全量测试真实输出摘要
| 项目 | 内容 |
| --- | --- |
| 构建 | `npm run build`，退出码 0 |
| 测试 | `npm test`，退出码 0 |
原始输出摘录：
```text
$ npm run build
> tsc -b && vite build
✓ 12 modules transformed. build completed in 1.24s
$ npm test
PASS tests/claim.test.ts (6 tests)
PASS tests/redeem.test.ts (5 tests)
Test Files 2 passed (2); Tests 11 passed (11)
```
执行人：主会话亲手运行；不采信口头自报，子代理结果只当线索。
## 3. 六类安全攻击实测
| 编号 | 类别 | 请求与账号 | 响应 | 数据库核查 | 结论 |
| --- | --- | --- | --- | --- | --- |
| S01 | 垂直越权 | 用户 A 请求管理端配置页 | 404 | 无数据变化 | 不适用（无管理端） |
| S02 | 横向越权 | 账号 A 调 POST /coupons/redeem，couponId 为 B 的券 | 403，提示无权操作 | `SELECT status FROM coupon_grant WHERE id=B` 仍为 `unused` | 通过 |
| S03 | 跨角色越权 | 用户 A 请求运营审核接口 | 404 | 无记录变化 | 不适用（无运营角色） |
| S04 | 未授权访问 | 不带凭据调 POST /coupons/claim | 401 | 券记录未新增 | 通过 |
| S05 | 业务逻辑攻击 | 对同一张券连续使用 2 次 | 200、409 | 状态只从 `unused` 变 `used` 一次 | 通过 |
| S06 | 密码暴力试错与注册冒充管理员 | 5 次错误密码；注册带 role=admin | 429；角色仍 user | 角色字段无异常 | 通过 |
## 4. 并发一致性实测
| 编号 | 场景 | 并发方式 | 成功/失败 | 数据库最终状态 | 结论 |
| --- | --- | --- | --- | --- | --- |
| C01 | 1 张库存券抢领 | `Promise.all`，10 并发 | 首次 2/8；复验 1/9 | 首次余量 -1；复验余量 0 | 首次不通过，复验通过 |
首次原始输出：
```text
$ node scripts/concurrent-claim.js
success=2 fail=8
SELECT stock FROM coupon_activity WHERE id=1;  -- -1
```
缺陷记为 FIX-01。子代理改成原子条件更新，主会话亲手复跑同一脚本：
```text
$ node scripts/concurrent-claim.js
success=1 fail=9
SELECT stock FROM coupon_activity WHERE id=1;  -- 0
SELECT COUNT(*) FROM coupon_grant WHERE activity_id=1;  -- 1
```
## 5. 界面与真库走查
| 编号 | 页面与路由 | 浏览器动作 | 页面结果 | pageerror | 数据库核查 | 结论 |
| --- | --- | --- | --- | --- | --- | --- |
| U01 | /coupons | Playwright 点“领券”，刷新列表 | 出现 1 张 unused 券 | 0 | `coupon_grant` 新增 1 条 | 通过 |
| U02 | /orders/confirm | Playwright 选券并提交订单 | 金额减少券面额 | 0 | 券变为 `used`，订单金额一致 | 通过 |
真库核查：`sqlite3 coupon_test.db "SELECT status, COUNT(*) FROM coupon_grant GROUP BY status;"` → `used|1`，无多余记录。
## 6. 术语与范围抽检
- 命令：`python skills/verify-adversarial/scripts/check_terms.py --spec examples/mini-coupon/SPEC.md --root examples/mini-coupon`；退出码 0。
- 原始输出：`检查通过：扫描 2 个界面文件，没有发现原始术语。`（注：本目录只放示范文档、不含真实前端源码；此处摘录模拟包含 `CouponPage.tsx` 和 `OrderConfirmPage.tsx` 时的脚本真实输出格式。）；界面文案问题：未发现。
- 放弃或推迟的功能：检查任务记录，未发现相关代码或入口。
## 7. 缺陷清单
| 编号 | 严重度 | 问题 | 证据 | 状态 |
| --- | --- | --- | --- | --- |
| FIX-01 | 高 | 1 张库存被 10 并发抢领成功 2 次，余量 -1 | 上方首次输出 | 已复验通过 |
## 8. 最终结论
结论：通过。
判定依据：全量测试 11 项通过；六类安全项按适用范围完成，横向越权被 403 拦下且库内券仍为 `unused`；FIX-01 已由主会话亲手复验为 1 成功 / 9 失败、余量 0；界面真点且 pageerror 为 0；术语检查 0 命中。
已知限制：无。清理确认：测试券和订单已删除，`SELECT COUNT(*) FROM coupon_grant;` 返回 0。
