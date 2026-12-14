EN = "`qwertyuiop[]asdfghjkl;'zxcvbnm,."
RU = "ёйцукенгшщзхъфывапролджэячсмитьбю"
SWITCH = str.maketrans(EN + RU, RU + EN)


def normalize(text):
    return " ".join(text.casefold().split()).replace("ё", "е")


def one_typo(query, text):
    # Compare substrings with a single deletion, insertion, replacement or adjacent swap.
    size = len(query)
    if size < 4:
        return False
    for start in range(len(text) - size + 2):
        part = text[start:start + size + 1]
        i = 0
        while i < min(size, len(part)) and query[i] == part[i]:
            i += 1
        if (part[i:size - 1] == query[i + 1:] or part[i + 1:size] == query[i + 1:]
                or part[i + 1:size + 1] == query[i:]
                or (i + 1 < size and part[i:i + 2] == query[i:i + 2][::-1] and part[i + 2:size] == query[i + 2:])):
            return True
    return False


def rank(name, query, switched):
    text = normalize(name)
    if text == query:
        return 0
    if text == switched:
        return 1
    if query in text or switched in text:
        return 2
    if one_typo(query, text) or one_typo(switched, text):
        return 3
    return None


def search(categories, raw):
    query = normalize(raw)
    if not query:
        return categories
    switched = normalize(raw.casefold().translate(SWITCH))
    results = []
    for category in categories:
        matches = []
        for item in category.items.all():
            score = rank(item.name, query, switched)
            if score is not None:
                matches.append((score, item))
        if matches:
            matches.sort(key=lambda pair: pair[0])
            results.append((matches[0][0], {
                "id": category.pk, "name": category.name, "sort_order": category.sort_order,
                "items": [item for _, item in matches],
            }))
    results.sort(key=lambda pair: pair[0])
    return [category for _, category in results]
