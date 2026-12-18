This module adds dropship pickings to the accrued expenses and accrued
revenues of *account_cutoff_picking*: a dropship received and not billed
gives an accrued expense, delivered and not invoiced an accrued revenue.

Since Odoo 17.0, a dropship picking has its own operation type code
(`dropship`), neither `incoming` nor `outgoing`, so
*account_cutoff_picking* ignores it without this module.
