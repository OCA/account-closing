This module fixes and extends the inventory valuation of Odoo (stock
closing and accruals):

- Every cost update, stock move value correction and lot cost change posts its
  inventory value change right away on a stock revaluation account, instead of
  it reaching stock variation at the closing.
- The stock closing can be split per product, and the Inventory Valuation report
  can show the stock variation per product before the closing.
- Accruals of standard-cost products are booked at the standard price, with the
  rest on the price difference account, like the vendor bill; every accrual line
  of an order line carries its product.
- Received-not-billed accruals of periodic FIFO and AVCO products are booked on
  stock valuation.
- The stock report shows the stock account of each product and can be grouped by
  it.
