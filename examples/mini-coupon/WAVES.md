# 分批计划：活动优惠券领取与使用

关联 SPEC：examples/mini-coupon/SPEC.md
计划状态：检查通过

## 全局冻结约定
- 接口响应包装：所有接口返回 { code, data, message }，错误码在 src/types/coupon.ts 定义。
- 券状态枚举：unused / used / expired，字符串值不变。
- 名称约定：表名 coupon 和 coupon_grant，字段名用小写驼峰。
- 分页字段：page、pageSize、total；列表接口统一使用。
- 冻结任务：Wave 0；冻结项建好并通过回归后再开并行波。
- 回归结果：冻结任务先跑 npm test，通过后才进入 Wave 1。

## 共享文件清单
以下文件由每批任务完成后统一合并，派发给子代理的任务不能写入：
- `prisma/schema.prisma`
- `src/app.ts`

## Wave 0：共享数据模型与基础类型
本波目标：先把共享类型和错误码定下来，后续两波按同一份契约施工。

### T0: 优惠券共享类型与错误码定义
- 依赖：无。
- 推荐子代理类型：单代理串行执行。
- 独占写入：`src/types/coupon.ts`
- 接口契约：导出 CouponStatus、CouponRecord、ApiError 类型，以及库存不足、重复领券、无权访问三个错误码。
- 验收标准：npx tsc --noEmit 通过；类型名和错误码与全局冻结约定一致。

## Wave 1：领券与使用优惠券并行开发
本波目标：领券和使用优惠券可以按同一份类型并行开发，最后合成一条完整的领券下单流程。

### T1: 领券接口与并发防超发
- 依赖：T0。
- 推荐子代理类型：复杂后端子代理。
- 独占写入：`src/api/claim.ts`, `tests/claim.test.ts`
- 接口契约：POST /coupons/claim，入参 activityId，返回 { code, data, message }；库存不足时返回明确错误码。
- 验收标准：npm test -- claim 通过；10 并发抢 1 张库存最多成功 1 次，剩余库存不小于 0。

### T2: 使用优惠券接口与前端领券页
- 依赖：T0。
- 推荐子代理类型：前端与接口子代理。
- 独占写入：`src/api/redeem.ts`, `src/pages/CouponPage.tsx`
- 接口契约：POST /coupons/redeem，入参 couponId 和 orderId；页面调用领券接口并展示券状态。
- 验收标准：npm test -- redeem 通过；账号 A 使用账号 B 的券时返回 403，券状态保持 unused。

### T3: 订单确认页与优惠券抵扣展示
- 依赖：T0。
- 推荐子代理类型：前端子代理。
- 独占写入：`src/pages/OrderConfirmPage.tsx`
- 接口契约：订单确认页调用 POST /coupons/redeem，入参 couponId 和 orderId，按返回的优惠券抵扣金额更新订单应付金额。
- 验收标准：在订单确认页选择一张可用券并提交后，订单应付金额减少券面额，页面没有报错。
- 本批合并后回归测试：`npm test`

## 检查记录
- 同波写入范围检查：2026-12-10 执行，检查通过：同一波次内没有发现写入范围冲突。
- 防范围跑偏检查：2026-12-10 执行，检查通过：两个已推迟或放弃的能力都没有出现在任务里。
