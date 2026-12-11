"""Russian-language interface for the Smart Beauty teaching project."""
from decimal import Decimal
from hashlib import sha256
from html import escape
from pathlib import Path
from uuid import uuid4

import pandas as pd
import streamlit as st

from analytics import render_analytics
from catalog import METHODS, Recommender, read_catalog

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data" / "smart_beauty_processed.csv"

st.set_page_config(page_title="Умная косметичка", page_icon="🌸", layout="wide")
favorite_bridge = st.components.v2.component(
    "smart_beauty_favorites", js=(ROOT / "assets" / "favorites.js").read_text(encoding="utf-8")
)
st.markdown((ROOT / "assets" / "style.css").read_text(encoding="utf-8"), unsafe_allow_html=True)
st.markdown(
    """
    <header class="sb-hero">
      <div class="sb-copy">
        <div class="sb-brand">Smart Beauty</div>
        <h1>Умная косметичка</h1>
        <p>Сравнивайте составы, находите аналоги и сохраняйте средства в косметичку.</p>
      </div>
      <div class="sb-art" aria-hidden="true">
        <div class="sb-orbit"></div><div class="sb-bottle"></div><div class="sb-jar"></div>
      </div>
    </header>
    """,
    unsafe_allow_html=True,
)


def money(value):
    return f"{value:,.2f}".replace(",", " ").replace(".", ",").removesuffix(",00") + " ₽"


def package(row):
    if pd.notna(row["volume_ml"]):
        return f"{row['volume_ml']:g} мл"
    return f"{row['weight_g']:g} г"


def unit_price(row):
    if pd.notna(row["price_per_100_ml"]):
        return f"{money(row['price_per_100_ml'])} за 100 мл"
    return f"{money(row['price_per_100_g'])} за 100 г"


def queue_favorite(key, product_id, add):
    st.session_state[f"{key}-basket-action"] = {"id": product_id, "add": add, "token": uuid4().hex}


def load_favorites(digest):
    key = f"{digest}-basket"
    action_key = f"{digest}-basket-action"
    action = st.session_state.get(action_key)
    state = st.session_state.get(key, {})
    previous = state.get("basket") if state else None
    result = favorite_bridge(
        key=key, default={"basket": None}, on_basket_change=lambda: None,
        data={"storageKey": f"smart-beauty.favorites.{digest}", "snapshot": previous, "action": action},
    ).basket
    if result and action and result["token"] == action["token"]:
        st.session_state.pop(action_key, None)
    return result, action_key in st.session_state


def product_card(row, key):
    badges = []
    if "score" in row:
        badges.append(f'Сходство {row["score"]:.1%}'.replace(".", ","))
    if "unit_savings" in row:
        unit = "мл" if pd.notna(row["volume_ml"]) else "г"
        badges.append(f'Экономия {money(row["unit_savings"])} за 100 {unit}')
    pills = "".join(f'<span class="sb-pill">{badge}</span>' for badge in badges)
    st.markdown(
        f'<article class="sb-card"><span class="meta">{escape(row["brand"])} · {escape(row["category"])}</span>'
        f'<h3>{escape(row["name"])}</h3><span class="price">{money(row["price"])}</span>'
        f'<span class="size"> · {package(row)} · {unit_price(row)}</span>{pills}</article>',
        unsafe_allow_html=True,
    )
    with st.expander("Состав и сведения"):
        if "shared" in row:
            st.markdown(f'**Общие ингредиенты с выбранным средством · {len(row["shared"])}**')
            ingredient_tags(row["shared"])
            st.markdown("**Исходный состав**")
        st.text(row["skin_type"] or "Тип кожи не указан производителем.")
        if row["description"]:
            st.text(row["description"])
        st.markdown(f'<p class="sb-incis">{escape(row["ingredients"])}</p>', unsafe_allow_html=True)
        if row["source"] or row["collected_at"]:
            st.caption(" · ".join(filter(None, (row["source"], row["collected_at"]))))
        if row["product_url"]:
            st.link_button("Открыть карточку источника ↗", row["product_url"])
    selected = row["id"] in favorite_ids
    st.button("Убрать из косметички" if selected else "В косметичку ♡",
              key=f"{key}-favorite-{row['id']}", on_click=queue_favorite,
              args=(digest, row["id"], not selected), disabled=basket_pending)


def ingredient_tags(tokens):
    if tokens:
        pills = "".join(f'<span class="sb-pill">{escape(token)}</span>' for token in tokens)
        st.markdown(f'<div class="sb-incis">{pills}</div>', unsafe_allow_html=True)
    else:
        st.caption("Список пуст.")


def choose_product(table, label, key, index=0):
    return st.selectbox(label, table.index, index=index,
                        format_func=lambda item: f"{table.at[item, 'name']} · {package(table.loc[item])}", key=key)


def catalogue(table, key):
    st.subheader("Каталог ухода")
    query = st.text_input("Поиск по названию, бренду или ингредиенту", placeholder="Например, ниацинамид или niacinamide",
                          key=f"{key}-query").strip()
    with st.expander("Фильтры и сортировка"):
        first, second = st.columns(2)
        categories = first.multiselect("Категории", sorted(table["category"].unique()),
                                       key=f"{key}-category", placeholder="Все категории")
        brands = second.multiselect("Бренды", sorted(table["brand_group"].unique()),
                                    key=f"{key}-brand", placeholder="Все бренды")
        price_low, price_high = float(table["price"].min()), float(table["price"].max())
        price_range = (price_low, price_high)
        if price_low < price_high:
            price_range = st.slider("Цена упаковки в рублях", price_low, price_high, price_range,
                                    key=f"{key}-price")
        sort = st.selectbox("Порядок", ("По названию", "Сначала дешевле", "Сначала дороже"), key=f"{key}-sort")
    filtered = table.loc[table["price"].between(*price_range)]
    if categories:
        filtered = filtered[filtered["category"].isin(categories)]
    if brands:
        filtered = filtered[filtered["brand_group"].isin(brands)]
    if query:
        haystack = filtered["name"] + " " + filtered["brand"] + " " + filtered["ingredients"]
        for word in query.split():
            filtered = filtered.loc[haystack.str.contains(word, case=False, regex=False, na=False)]
            haystack = haystack.loc[filtered.index]
    if sort == "По названию":
        filtered = filtered.sort_values("name", key=lambda names: names.str.casefold())
    else:
        filtered = filtered.sort_values(["price", "name"], ascending=[sort == "Сначала дешевле", True])
    st.caption(f"Найдено товаров: {len(filtered)}")
    if filtered.empty:
        st.info("Измените запрос или сбросьте один из фильтров.")
        return
    page_size = 6
    pages = (len(filtered) + page_size - 1) // page_size
    page_key = f"{key}-page-{sha256('|'.join(filtered.index).encode()).hexdigest()[:10]}"
    cards = st.container()
    page = st.number_input("Страница", min_value=1, max_value=pages, value=1, step=1,
                           key=page_key) if pages > 1 else 1
    with cards:
        for _, row in filtered.iloc[(page - 1) * page_size:page * page_size].iterrows():
            product_card(row, "catalogue")


def compare(table, engine, key):
    st.subheader("Сравнение составов")
    left_col, right_col = st.columns(2)
    with left_col:
        first_id = choose_product(table, "Первое средство", f"{key}-left")
    with right_col:
        second_id = choose_product(table, "Второе средство", f"{key}-right", min(1, len(table) - 1))
    if first_id == second_id:
        st.info("Выберите два разных средства.")
        return
    cosine, jaccard, common, only_left, only_right = engine.comparison(first_id, second_id)
    left_col.metric("TF-IDF · косинус", f"{cosine:.1%}")
    right_col.metric("Коэффициент Жаккара", f"{jaccard:.1%}")
    with left_col:
        product_card(table.loc[first_id], "compare-left")
    with right_col:
        product_card(table.loc[second_id], "compare-right")
    st.markdown(f"**Общие ингредиенты · {len(common)}**")
    ingredient_tags(common)
    with st.expander("Только в первом средстве"):
        ingredient_tags(only_left)
    with st.expander("Только во втором средстве"):
        ingredient_tags(only_right)


def alternatives(table, engine, key):
    st.subheader("Подбор аналогов")
    selected = choose_product(table, "Средство для подбора", f"{key}-target")
    first, second = st.columns(2)
    method = first.selectbox("Метод сходства", METHODS, key=f"{key}-method")
    limit = second.selectbox("Количество результатов", (3, 5, 10), index=1, key=f"{key}-limit")
    same = first.checkbox("Только из той же категории", value=True, key=f"{key}-same")
    cheaper = second.checkbox("Только дешевле на 100 мл или 100 г", key=f"{key}-cheaper")
    st.caption(f"Выбранное средство стоит {unit_price(table.loc[selected])}.")
    similar = engine.recommend(selected, method, same, cheaper, limit)
    if similar.empty:
        st.info("При этих условиях похожих средств нет. Попробуйте изменить фильтры.")
        return
    st.caption(f"Результатов: {len(similar)}")
    for _, row in similar.iterrows():
        product_card(row, "alternatives")


def my_bag(table):
    st.subheader("Сохранённые средства")
    if not basket["persisted"]:
        st.info("Хранилище браузера недоступно. Косметичка сохраняется на время текущей сессии.")
    if not favorite_ids:
        st.info("Косметичка пока пуста. Добавьте средство из каталога, сравнения или аналогов.")
        return
    saved = table.loc[favorite_ids]
    total = sum((Decimal(str(price)) for price in saved["price"]), Decimal(0))
    left, right = st.columns(2)
    left.metric("Сохранено средств", len(saved))
    right.metric("Общая стоимость", money(total))
    st.caption("По одной упаковке каждого средства по цене на дату сбора.")
    for _, row in saved.iterrows():
        product_card(row, "bag")


def about(table):
    st.subheader("Данные и методы")
    st.markdown(
        """
        **TF-IDF** повышает вес ингредиентов, которые реже встречаются в каталоге. Близость составов
        измеряется косинусом между векторами. **KNN** ищет ближайших соседей по той же метрике, поэтому
        при одинаковых фильтрах порядок может совпасть. **Коэффициент Жаккара** делит число общих
        ингредиентов на размер объединения двух списков.

        Порядок и концентрации ингредиентов не участвуют в расчёте сходства. Цена относится к дате сбора.
        Для поиска более дешёвых аналогов сравниваются цены внутри одной единицы измерения.
        """
    )
    if table is not None:
        dates = sorted(filter(None, table["collected_at"].unique()))
        if dates:
            st.caption("Даты сбора · " + ", ".join(dates[:10]))
        for source, count in table.loc[table["source"].ne(""), "source"].value_counts().items():
            st.text(f"{source} · {count} карточек")


@st.cache_resource(show_spinner=False)
def load_local_file(payload):
    table = read_catalog(payload)
    return table, Recommender(table)


has_local_catalog = DATA.is_file()
if has_local_catalog:
    try:
        payload = DATA.read_bytes()
    except OSError:
        st.error("Не удалось прочитать файл каталога в папке data.")
        st.stop()
else:
    st.subheader("Загрузите каталог")
    st.caption("Файл CSV используется в текущей сессии и передаётся серверу приложения для расчётов.")
    upload = st.file_uploader("Каталог косметики в CSV", type="csv", max_upload_size=10)
    payload = upload.getvalue() if upload else None
if payload is None:
    st.session_state.pop("uploaded_catalog", None)
    with st.expander("Какие столбцы нужны и как считается сходство"):
        st.code("id, name, brand, category, price, volume_ml, weight_g, ingredients, ingredients_ml")
        about(None)
    st.stop()

digest = sha256(payload).hexdigest()
try:
    if has_local_catalog:
        products, engine = load_local_file(payload)
    else:
        uploaded_catalog = st.session_state.get("uploaded_catalog")
        if uploaded_catalog is None or uploaded_catalog[0] != digest:
            products = read_catalog(payload)
            uploaded_catalog = digest, products, Recommender(products)
            st.session_state["uploaded_catalog"] = uploaded_catalog
        _, products, engine = uploaded_catalog
except (ValueError, OSError) as exc:
    st.error(f"Ошибка загрузки каталога. {exc}")
    st.stop()

basket, basket_pending = load_favorites(digest)
if basket is None:
    st.caption("Загружаем косметичку из браузера…")
    st.stop()
favorite_ids = list(dict.fromkeys(item for item in basket["ids"] if item in products.index))

st.markdown(
    f'<div class="sb-stats"><div class="sb-stat"><strong>{len(products)}</strong>товаров</div>'
    f'<div class="sb-stat"><strong>{products["brand_group"].nunique()}</strong>брендов</div>'
    f'<div class="sb-stat"><strong>{products["category"].nunique()}</strong>категорий</div></div>',
    unsafe_allow_html=True,
)
tabs = st.tabs(["Каталог", "Сравнение", "Аналоги", "Моя косметичка", "Аналитика", "Данные и методы"],
               key=f"{digest}-sections")
with tabs[0]:
    catalogue(products, digest)
with tabs[1]:
    compare(products, engine, digest)
with tabs[2]:
    alternatives(products, engine, digest)
with tabs[3]:
    my_bag(products)
with tabs[4]:
    render_analytics(products, digest, money)
with tabs[5]:
    about(products)
