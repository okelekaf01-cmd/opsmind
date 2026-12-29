# 一笔订单退两次，收入为什么会多出 200 美元

[样例数据](../tests/automated/evals/golden_investigation/project.sql) · [参考查询](../tests/automated/evals/golden_investigation/cases.json) · [复现步骤](EVALUATION.md)

订单 O101 的金额是 200 美元，二月分两次退款，分别退了 50 和 25。按原订单归属，净收入应为 125。如果把订单直接连接到两笔退款，再对每行的订单金额减退款求和，就会得到 325。两行都带着同一个 200，订单被多算了一次。

## 先确定每一行代表什么

在空的 DuckDB 中加载样例脚本，先把退款汇总到订单，再连接已支付订单。

```sql
WITH refunds_by_order AS (
    SELECT order_id, SUM(refund_amount) AS refunded
    FROM refunds
    GROUP BY order_id
)
SELECT SUM(o.gross_amount - COALESCE(r.refunded, 0)) AS net_revenue
FROM orders AS o
LEFT JOIN refunds_by_order AS r ON r.order_id = o.order_id
WHERE o.status = 'paid';
```

全期已支付金额 890 美元，扣掉已支付订单的退款 335 美元，净收入是 **555 美元**。取消订单 O102 及其退款一起排除。没有退款的订单由左连接保留。

## 再确定退款属于哪个月

如果问题是「一月下单的客户最终贡献了多少收入」，O101 的两笔退款都应回到一月。样例中一月的两笔订单最终贡献 195 美元。如果问题改为「一月底当时能看到多少净收入」，只能扣掉一月已发生的 30 美元退款，结果是 270 美元。

因此验收 AI 生成的查询时，需要同时核对连接粒度、退款归属和数据截止时间。OpsMind 的查询卡片允许查看和修正 SQL，固定收入模板还要求确认口径。两条 SQL 即使给出相同数字，仍需要人判断它们回答的是哪一个问题。
