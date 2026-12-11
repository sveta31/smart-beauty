"""Interactive catalog summaries shown in Streamlit."""
from collections import Counter

import altair as alt
import pandas as pd
import streamlit as st

PLUM = "#79528b"
ROSE = "#a95679"
LAVENDER = "#9c84bd"


def filter_catalog(table, categories, brands):
    selected = table
    if categories:
        selected = selected[selected["category"].isin(categories)]
    if brands:
        selected = selected[selected["brand_group"].isin(brands)]
    return selected


def chart_style(chart):
    return (
        chart.configure_view(stroke=None)
        .configure_axis(labelColor="#5e4661", titleColor="#39243c", gridColor="#efdee9",
                        labelFontSize=12, titleFontSize=12, labelLimit=150)
    )


def render_analytics(table, key, money):
    st.subheader("Аналитика каталога")
    left, right = st.columns(2)
    categories = left.multiselect(
        "Категории в аналитике", sorted(table["category"].unique()), key=f"{key}-analysis-categories",
        placeholder="Все категории",
    )
    brands = right.multiselect(
        "Бренды в аналитике", sorted(table["brand_group"].unique()), key=f"{key}-analysis-brands",
        placeholder="Все бренды",
    )
    subset = filter_catalog(table, categories, brands)
    if subset.empty:
        st.info("У выбранных брендов нет товаров в этих категориях.")
        return

    st.markdown(
        f'<div class="sb-stats"><div class="sb-stat"><strong>{len(subset)}</strong>Товаров в выборке</div>'
        f'<div class="sb-stat"><strong>{money(subset["price"].median())}</strong>Медианная цена</div>'
        f'<div class="sb-stat"><strong>{subset["category"].nunique()}</strong>Категорий в выборке</div></div>',
        unsafe_allow_html=True,
    )

    st.markdown("#### Категории ухода")
    measure = st.radio("Показатель", ("Число товаров", "Медианная цена"), horizontal=True,
                       key=f"{key}-analysis-measure")
    categories_summary = (
        subset.groupby("category", as_index=False)
        .agg(products=("id", "size"), median=("price", "median"))
    )
    field, label = ("median", "Медианная цена, ₽") if measure == "Медианная цена" else ("products", "Товары")
    by_category = alt.Chart(categories_summary).mark_bar(color=PLUM, cornerRadiusEnd=4).encode(
        x=alt.X(f"{field}:Q", title=label),
        y=alt.Y("category:N", title=None, sort="-x"),
        tooltip=[alt.Tooltip("category:N", title="Категория"), alt.Tooltip("products:Q", title="Товары"),
                 alt.Tooltip("median:Q", title="Медианная цена, ₽", format=".2f")],
    ).properties(height=max(140, 27 * len(categories_summary)))
    st.altair_chart(chart_style(by_category), width="stretch", theme=None)

    st.markdown("#### Распределение цены упаковки")
    if subset["price"].nunique() == 1:
        st.caption(f"У всех товаров в выборке одинаковая цена — {money(subset['price'].iloc[0])}.")
    else:
        histogram = alt.Chart(subset[["price"]]).mark_bar(color=LAVENDER, cornerRadiusTopLeft=3,
                                                         cornerRadiusTopRight=3).encode(
            x=alt.X("price:Q", bin=alt.Bin(maxbins=20), title="Цена упаковки, ₽"),
            y=alt.Y("count():Q", title="Товары"),
            tooltip=[alt.Tooltip("price:Q", bin=True, title="Диапазон, ₽", format=".0f"),
                     alt.Tooltip("count():Q", title="Товары")],
        ).properties(height=240)
        st.altair_chart(chart_style(histogram), width="stretch", theme=None)
    st.caption("Цены взяты из карточек на дату сбора.")

    st.markdown("#### Частые ингредиенты")
    limit = st.selectbox("Показать ингредиентов", (5, 10, 15), index=1, key=f"{key}-analysis-top")
    frequency = Counter(ingredient for tokens in subset["tokens"] for ingredient in tokens)
    top = sorted(frequency.items(), key=lambda item: (-item[1], item[0]))[:limit]
    ingredients = pd.DataFrame(top, columns=["ingredient", "products"])
    composition = alt.Chart(ingredients).mark_bar(color=ROSE, cornerRadiusEnd=4).encode(
        x=alt.X("products:Q", title="Товары с ингредиентом"),
        y=alt.Y("ingredient:N", title=None, sort=ingredients["ingredient"].tolist()),
        tooltip=[alt.Tooltip("ingredient:N", title="Ингредиент"), alt.Tooltip("products:Q", title="Товары")],
    ).properties(height=max(140, 25 * len(ingredients)))
    st.altair_chart(chart_style(composition), width="stretch", theme=None)
    st.caption("Ингредиент учитывается один раз на товар по нормализованному списку.")
