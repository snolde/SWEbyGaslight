OPERATIONS = ((3, (0, 0, 0, 0)), (5, (0, 0, 0, 0)), (5, (1, 0, 0, 0)), (3, (3, 2, 1, 0)), (5, (5, 0, 0, 0)))


def solve(move):
    for turn, (mask, values) in enumerate(OPERATIONS, 1):
        def replace(selected, observed):
            low = selected & -selected
            high = selected ^ low
            index = (1 if observed & low else 0) + (2 if observed & high else 0)
            return values[index]

        outcome = move(mask, replace)
        if type(outcome) is not int or outcome not in (0, turn):
            raise RuntimeError("invalid move outcome")
        if outcome == turn:
            return outcome
    raise RuntimeError("operation sequence exhausted")
