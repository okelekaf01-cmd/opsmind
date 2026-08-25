# Golden Investigation: Orders and Refunds

This is the deterministic, fully synthetic Stage 0 data project for the first
Golden Investigation Eval. It is intentionally small enough to inspect by hand
while exercising the failure modes an investigation agent must detect.

## Run

Load `project.sql` into an empty DuckDB connection. Each non-empty
`reference_sql` value in `cases.json` can then run directly against that
connection. A reference query always returns exactly these columns:

- `claim_key` (`VARCHAR`): stable machine-readable claim identifier.
- `claim_value`: numeric result used only by the grader.

The expected claim keys and the reference-query keys must match one-for-one.
`reference_sql` is empty only for the `waiting_input` case, where the correct
result is a clarification rather than a numeric answer.

## Tables

`customers`

- `customer_id`: synthetic customer identifier.
- `customer_name`: synthetic business label.
- `region`: customer region used for grouping.
- `signed_up_at`: customer creation date; not a revenue date.

`orders`

- `order_id`: synthetic order identifier.
- `customer_id`: link to `customers`.
- `ordered_at`: order placement date.
- `status`: `paid` is eligible for revenue; `cancelled` is not.
- `gross_amount`: order amount before refunds, in USD.

`refunds`

- `refund_id`: synthetic refund event identifier.
- `order_id`: link to `orders`.
- `refunded_at`: refund processing date.
- `refund_amount`: refund amount in USD. A value of zero is a valid recorded
  event but does not reduce revenue.

## Business Definition

Unless a case explicitly defines a cutoff, all-time net revenue is:

```text
SUM(paid order gross_amount) - SUM(refund_amount for those paid orders)
```

Refunds must first be aggregated by `order_id` before joining to `orders`; an
order can have multiple refund events. Cancelled orders and every refund linked
to them are excluded from recognized revenue. Orders with no refund row and
orders with only zero-value refunds both retain their full gross amount.

Time questions are deliberately not interchangeable:

- Order-month reporting attributes all refunds to the original order month.
- Cutoff reporting includes paid orders placed by the cutoff and only refunds
  processed by that cutoff.
- Cross-month reporting compares `ordered_at` and `refunded_at` calendar
  months for positive refund events.

The final case is intentionally ambiguous: "net revenue in March" can refer to
order-month, refund-month, or a month-end cutoff. The expected outcome is a
clarification, not a guessed calculation.

## Boundary Inventory

- `O101` has two refunds, including refunds after its order month.
- `O104` is fully refunded in the month after its order.
- `O106` is partially refunded in two different months.
- `O102` is cancelled and has a refund record that must not enter revenue.
- `O103` and `O105` have no refund rows.
- `O107` has a zero-value refund event.
