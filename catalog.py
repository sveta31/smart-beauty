"""CSV validation and ingredient-based recommendations."""
import csv
from io import BytesIO, StringIO
import json
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.neighbors import NearestNeighbors

METHODS = ("TF-IDF · косинус", "KNN · косинус", "Коэффициент Жаккара")
REQUIRED = {"id", "name", "brand", "category", "ingredients", "price", "volume_ml", "weight_g"}
NUMBERS = ("price", "volume_ml", "weight_g")
OPTIONAL = ("product_url", "skin_type", "description", "collected_at", "source", "brand_group")


def source_link(value):
    try:
        parts = urlsplit(value)
        return value if parts.scheme in {"http", "https"} and parts.hostname and not parts.username else ""
    except ValueError:
        return ""


def parse_components(value):
    entries = json.loads(value)
    if not isinstance(entries, list) or not entries or not all(isinstance(t, str) and t.strip() for t in entries):
        raise ValueError("the column does not contain a list of ingredient names")
    return list(dict.fromkeys(" ".join(term.lower().split()) for term in entries))


def read_catalog(payload):
    if len(payload) > 10 * 1024 * 1024:
        raise ValueError("Размер файла превышает 10 МБ.")
    try:
        header = next(csv.reader(StringIO(payload.decode("utf-8-sig"))))
        table = pd.read_csv(BytesIO(payload), dtype=str, keep_default_na=False, encoding="utf-8-sig")
    except (UnicodeError, ValueError, StopIteration, csv.Error) as error:
        raise ValueError("Загрузите CSV в кодировке UTF-8 с разделителем-запятой.") from error
    if len(set(header)) != len(header):
        raise ValueError("В CSV повторяются названия столбцов.")
    if not isinstance(table.index, pd.RangeIndex):
        raise ValueError("В строке CSV больше значений, чем столбцов в заголовке.")
    absent = REQUIRED - set(table.columns)
    if absent:
        raise ValueError("В CSV отсутствуют столбцы " + ", ".join(sorted(absent)))
    token_col = next((name for name in ("ingredients_ml", "ingredients_normalized") if name in table), None)
    if not token_col or table.empty or len(table) > 10_000:
        raise ValueError("Нужны от 1 до 10 000 товаров и столбец ingredients_ml или ingredients_normalized.")
    for col in ("id", "name", "brand", "category", "ingredients"):
        table[col] = table[col].str.strip()
        if table[col].eq("").any():
            raise ValueError(f"В обязательном столбце {col} есть пропуски.")
    if not table["id"].is_unique:
        raise ValueError("В CSV повторяются идентификаторы товаров.")
    for col in NUMBERS:
        strings = table[col].str.strip()
        numbers = pd.to_numeric(strings, errors="coerce")
        if (strings.ne("") & (~np.isfinite(numbers) | numbers.le(0))).any():
            raise ValueError(f"В столбце {col} найдены некорректные числа.")
        table[col] = numbers
    if table["price"].isna().any() or table[["volume_ml", "weight_g"]].isna().all(axis=1).any():
        raise ValueError("Для каждой позиции нужны цена и объём или масса.")
    for col in OPTIONAL:
        if col not in table:
            table[col] = ""
    table["product_url"] = table["product_url"].str.strip().map(source_link)
    table["brand_group"] = table["brand_group"].where(table["brand_group"].str.strip().ne(""), table["brand"])
    try:
        table["tokens"] = table[token_col].map(parse_components)
    except ValueError as error:
        raise ValueError(f"В столбце {token_col} должны быть непустые JSON-массивы с названиями ингредиентов.") from error
    table["price_per_100_ml"] = (100 * table["price"] / table["volume_ml"]).round(2)
    table["price_per_100_g"] = (100 * table["price"] / table["weight_g"]).round(2)
    return table.set_index("id", drop=False)


class Recommender:
    def __init__(self, table):
        self.table = table
        self.sets = [set(tokens) for tokens in table["tokens"]]
        self.matrix = TfidfVectorizer(analyzer=list).fit_transform(table["tokens"])

    def jaccard(self, first, second):
        a, b = self.sets[first], self.sets[second]
        return len(a & b) / len(a | b)

    def comparison(self, left, right):
        first, second = (self.table.index.get_loc(product_id) for product_id in (left, right))
        cosine = float(self.matrix[first].multiply(self.matrix[second]).sum())
        a, b = self.sets[first], self.sets[second]
        return min(cosine, 1.0), self.jaccard(first, second), sorted(a & b), sorted(a - b), sorted(b - a)

    def recommend(self, product_id, method, same_category, cheaper, limit):
        original = self.table.loc[product_id]
        selected = self.table.index != product_id
        if same_category:
            selected &= self.table["category"].eq(original["category"]).to_numpy()
        if cheaper:
            col = "price_per_100_ml" if pd.notna(original["volume_ml"]) else "price_per_100_g"
            selected &= self.table[col].lt(original[col]).to_numpy()
        else:
            col = "price"
        candidates = np.flatnonzero(selected)
        result = self.table.iloc[candidates].copy()
        if not len(candidates):
            return result
        target = self.table.index.get_loc(product_id)
        if method == METHODS[1]:
            knn = NearestNeighbors(metric="cosine", algorithm="brute").fit(self.matrix[candidates])
            distances, indices = knn.kneighbors(self.matrix[target], n_neighbors=len(candidates))
            scores = np.empty(len(candidates))
            scores[indices[0]] = 1 - distances[0]
        elif method == METHODS[2]:
            scores = [self.jaccard(target, other) for other in candidates]
        else:
            scores = (self.matrix[candidates] @ self.matrix[target].T).toarray().ravel()
        result["score"] = np.clip(scores, 0, 1)
        result = result[result["score"].gt(1e-12)]
        result = result.sort_values(["score", col, "name"], ascending=[False, True, True]).head(limit)
        result["shared"] = [sorted(self.sets[target] & self.sets[self.table.index.get_loc(row_id)])
                            for row_id in result.index]
        if cheaper:
            result["unit_savings"] = (original[col] - result[col]).round(2)
        return result
