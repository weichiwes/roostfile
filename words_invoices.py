"""Chinese wording for the invoice ledger (invoices.py): what 小栖 says when an invoice arrives."""

WORDS = {
    "New invoice {amount} from {seller}, number {count} this month": "收到发票 {amount}，{seller}，本月第 {count} 张",
    "New invoice {amount} from {seller}": "收到发票 {amount}，{seller}",
    "New invoice {amount}": "收到发票 {amount}",
    "New invoice from {seller}": "收到发票，{seller}",
    "{count} more new invoices, {amount} in total": "还有 {count} 张新发票，共 {amount}",
    "This invoice ({amount}, {seller}) was already claimed {when}": "这张发票（{amount}，{seller}）{when}已经报过",
    "This invoice was already claimed {when}": "这张发票 {when}已经报过",
    "in month {month}": "{month} 月",
    "in month {month} of {year}": "{year} 年 {month} 月",
}
