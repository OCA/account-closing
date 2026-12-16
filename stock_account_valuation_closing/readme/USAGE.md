## Revaluation account

Every change of the inventory value that is not a stock move is recorded in
Inventory > Reporting > Valuation Adjustments (developer mode), with its
*Inventory Impact* computed when the change is made:

- a cost update of the product: (new cost - old cost) x quantity on hand at the
  date of the update;
- an *Adjust Valuation* of a done stock move (FIFO/AVCO): the change of the
  inventory value of the product, so only the part still in stock (10 received
  at 10, 4 sold, receipt corrected to 120: impact 12). A correction of a
  standard-cost product has no impact;
- a cost change of a lot (lot-valuated products, also standard cost): the change
  of the value of the lot.

Each change with an impact posts a journal entry right away, in the stock
journal, dated at the change (company timezone): stock valuation against the
revaluation account of the category, both lines with the product. Example: 10
units, cost 10 -> 12: stock valuation +20, revaluation -20. In a locked period
Odoo moves the date to the first open period, as for any entry. The adjustment
shows its *Journal Entry*, the entry has a *Product Value* button. The stock
closing has no revaluation line: the change is already in the stock valuation
balance. Without a revaluation account no entry is posted and the change goes
to stock variation at the closing, as in standard.

For real-time products Odoo also corrects the journal entries of the stock moves
themselves, when their location has a valuation account (inventory adjustments,
production). The revaluation only posts what those entries leave: an *Adjust
Valuation* of an inventory gain is booked completely on the account of the
location, so its *Inventory Impact* is 0 and it has no revaluation entry.

A move correction or a lot cost change counts in the inventory value from the
date of the move (a standard-cost lot at every date), but its entry is dated at
the change: a closing dated before the change and made after it puts the
amount on stock variation, and the next closing takes it back.

Odoo might start posting the entries of adjustments itself, for real-time products
only, on stock variation
([odoo/odoo#284174](https://github.com/odoo/odoo/pull/284174)).
The module is ready for it: with a revaluation account the entry stays the one of
this module, without one Odoo posts its own.
That pull request also makes the date and the new cost editable; this module keeps
them read-only, because the revaluation entries do not follow such an edit
correctly: a change that was already closed to stock variation would be posted
again in full, and the entry of the next cost update would keep its old amount.

## Closing per product

With the setting on, the stock variation, location reclassification and
continental variation lines carry their product. After the
closing the balance of a product on its stock valuation account is its inventory
value. The totals per account are the same as without the setting. Journal items
without product (older closings, manual entries) are corrected on one line
without product: the first closing after switching the setting on posts large
lines per product and an opposite line without product.

The Inventory Valuation report has a *Per Product* toggle (off by default) to
review the stock variation per product before generating the entries: each stock
valuation account of the Stock Variation section lists its products right away
(inventory value minus the journal items of the product on the account, largest
amount first) and the line without product, as the closing per product would post
them at the report date. It is a preview, with or without the setting; the totals
per account do not change. A product line opens the product. Every line shows the name of its account,
also a stock account of another company.

## Accruals

For a real-time standard-cost product with a price difference account
(Anglo-Saxon only), a bill-to-receive accrual books stock valuation at quantity
x standard price of the accrual date and the rest on price difference, like the
vendor bill will; the accrual account keeps the order amount. Example: 10
received at 10, standard price 9: stock valuation 90, price difference 10, bills
to receive -100. The billed-not-received accrual does the opposite.

For a periodic FIFO or AVCO product, a bill-to-receive accrual books stock
valuation instead of the expense account of the product (often the stock
variation account): the goods are in the inventory value of the closing, so the
closing with accruals posts no stock variation for them, and the Inventory
Valuation report shows the accrual as inventory valuation. Example: 10 received
at 10, not billed: stock valuation 100, bills to receive -100, no closing line.
After the reversal and the bill (on the expense account) the next closing puts
stock valuation back on the inventory value. Billed-not-received accruals
(goods not in stock) and periodic standard-cost products keep the standard
accrual on the expense account.

Standard leaves periodic products out of the accruals of the stock closing and
the Inventory Valuation report; this module keeps the purchases of periodic FIFO
and AVCO products in them (bills to receive and billed not received), so the
closing with accruals stays correct for them.

Every accrual line of an order line carries its product, also the cost and
price difference lines; only the *Accrued total* lines have no product. The counterpart
lines are merged per product and account, never across products (standard merges
the products into one line; the upstream test `sale_stock`
`test_accrued_order_in_anglo_saxon_standard_perpetual_multiple_so_lines` fails
for that reason). The stock valuation and cost lines stay one per order line, as
in standard.

The accruals and the Inventory Valuation report read the cost of the products
(cost of the goods delivered not invoiced, standard price of the price difference)
as superuser: with a module that restricts the cost to a group, such as
`product_cost_security`, they work for users outside that group too, instead of
failing on an access error.

An accrual entry of several orders (the stock closing, or the wizard on several
orders) has one *Accrued total* line per accrual account and currency, instead
of one per order; the analytic distributions are blended as within one order.

An accrual entry with a line without account is refused with the categories to
fix, also in the stock closing with accruals. Standard skips that entry silently
while the Inventory Valuation report shows its amounts (for example sales
accruals without *Invoices to be Issued* account on the category or the
company). The wizard still shows its preview, so an *Accrual Account* can be
chosen instead.

## Stock report

Inventory > Reporting > Stock has a *Stock Account* column and group by: the
stock valuation account the closing uses for the product in the current company
(category, parent categories, company default). The Total Value is summed per
group, also at a past date. Note: the totals value every product of the
grouped search (as many as the stock report without grouping would show over all
pages), so grouping a database with many products takes a while.
