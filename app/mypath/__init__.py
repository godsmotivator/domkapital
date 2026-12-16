"""«Мой путь»: habits and goals next to the money records.

Everything lives in this package and in tables named path_*. The money tables are only ever read
(for the two habits that tick themselves). Habits belong to a person (Telegram id), even when the
ledger is shared, so `user_id` here is never the account id.
"""
