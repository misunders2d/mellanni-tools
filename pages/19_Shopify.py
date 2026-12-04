from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import streamlit as st

from login import require_login
from modules import gcloud_modules as gc
from modules.gcloud_modules import bigquery
from modules.restock_dashboard import calculate_inventory_isr

require_login()
st.set_page_config(
    page_title="Shopify units needed",
    page_icon="media/logo.ico",
    layout="wide",
    initial_sidebar_state="collapsed",
)


def pull_shopify_orders(start_date: str, end_date: str):
    query = """
    SELECT
        t1.id AS order_id,
        t1.name AS order_name,
        DATETIME(t1.created_at, 'America/Los_Angeles') AS order_date_pacific,
        line_item.sku AS sku,
        line_item.price AS sku_price,
        line_item.quantity AS sku_quantity,
        t1.fulfillment_status AS order_status
    FROM
        `mellanni-project-da.shopify.orders` AS t1,
        UNNEST(t1.line_items) AS line_item
    WHERE
        DATE(t1.created_at, 'America/Los_Angeles') BETWEEN @start_date AND @end_date
    """

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("start_date", "DATE", start_date),
            bigquery.ScalarQueryParameter("end_date", "DATE", end_date),
        ]
    )
    return gc.query_df(query, job_config)


def pull_amazon_inventory(start_date: str, end_date: str):

    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("start_date", "DATE", start_date),
            bigquery.ScalarQueryParameter("end_date", "DATE", end_date),
        ]
    )

    query = """
        SELECT
            DATE(snapshot_date) AS date,
            sku,
            Inventory_Supply_at_FBA AS amz_inventory,
        FROM
            `mellanni-project-da.reports.fba_inventory_planning`
        WHERE
            marketplace = 'US'
            AND DATE(snapshot_date) BETWEEN @start_date AND @end_date
        ORDER BY
            date DESC, sku ASC
    """

    return gc.query_df(query, job_config)


def pull_wh_inventory(start_date: str, end_date: str):
    job_config = bigquery.QueryJobConfig(
        query_parameters=[
            bigquery.ScalarQueryParameter("start_date", "DATE", start_date),
            bigquery.ScalarQueryParameter("end_date", "DATE", end_date),
        ]
    )

    wh_query = """
            SELECT
                date_date as date,
                ProductID AS sku,
                SUM(QtyAvailable) AS wh_inventory,
            FROM
                `mellanni-project-da.sellercloud.inventory_bins_partitioned`
            WHERE
                date_date  BETWEEN @start_date AND @end_date 
                AND Sellable = TRUE
                AND BinType != "Picking"
                AND NOT STARTS_WITH(BinName, "DS")
            GROUP BY
                date_date, ProductID
            """
    return gc.query_df(wh_query, job_config)


def load_inventory_isr(date_from, date_to):
    with ThreadPoolExecutor() as executor:
        amazon_job = executor.submit(pull_amazon_inventory, str(date_from), str(date_to))
        wh_job = executor.submit(pull_wh_inventory, str(date_from), str(date_to))
    amazon_inventory, wh_inventory = amazon_job.result(), wh_job.result()

    amazon_inventory["date"] = pd.to_datetime(amazon_inventory["date"]).dt.date
    wh_inventory["date"] = pd.to_datetime(wh_inventory["date"]).dt.date

    amazon_inventory["amz_inventory"] = pd.to_numeric(amazon_inventory["amz_inventory"])
    wh_inventory["wh_inventory"] = pd.to_numeric(wh_inventory["wh_inventory"])
    total_inventory = pd.merge(
        amazon_inventory, wh_inventory, how="outer", on=["date", "sku"], validate="1:1"
    ).fillna(0)
    total_inventory["amz_inventory"] = total_inventory[
        ["amz_inventory", "wh_inventory"]
    ].sum(axis=1)
    # astype: the shared helper returns object columns for an empty frame
    return calculate_inventory_isr(total_inventory, date_to, col_to_use="sku").astype(
        {"ISR": float, "ISR_short": float}
    )


def calculate_orders(date_from, date_to):
    shopify_orders = pull_shopify_orders(
        start_date=str(date_from), end_date=str(date_to)
    )
    shopify_orders["sku_price"] = pd.to_numeric(shopify_orders["sku_price"])
    shopify_orders["sku_quantity"] = pd.to_numeric(shopify_orders["sku_quantity"])

    days = (date_to - date_from).days + 1
    total = shopify_orders.groupby("sku")["sku_quantity"].sum()
    recent = shopify_orders[
        pd.to_datetime(shopify_orders["order_date_pacific"])
        >= pd.to_datetime(date_to) - timedelta(days=13)
    ]
    short = recent.groupby("sku")["sku_quantity"].sum()
    orders_grouped = (
        pd.DataFrame(
            {
                "total_units_sold": total,
                "long-term avg": total / days,
                "short-term avg": short / 14,
            }
        )
        .fillna(0)
        .reset_index()
    )
    return {"orders_grouped": orders_grouped, "shopify_orders": shopify_orders}


def process_data(date_from, date_to):
    with ThreadPoolExecutor() as executor:
        isr_job = executor.submit(load_inventory_isr, date_from, date_to)
        orders_job = executor.submit(calculate_orders, date_from, date_to)

    isr_data = isr_job.result()

    orders_data_dict = orders_job.result()
    orders_data = orders_data_dict["orders_grouped"]
    shopify_orders = orders_data_dict["shopify_orders"]

    combined = pd.merge(
        orders_data, isr_data, how="left", on="sku", validate="1:1"
    ).fillna(0)
    combined["long-term avg"] = (
        combined["long-term avg"] / combined["ISR"].replace(0, np.nan)
    ).fillna(0)
    combined["short-term avg"] = (
        combined["short-term avg"] / combined["ISR_short"].replace(0, np.nan)
    ).fillna(0)

    combined["avg corrected"] = (
        (0.6 * combined["short-term avg"]) + (0.4 * combined["long-term avg"])
    ).round(4)

    combined.loc[
        (combined["short-term avg"] / combined["long-term avg"]) > 5,
        "avg corrected",
    ] = ((0.1 * combined["short-term avg"]) + (0.9 * combined["long-term avg"])).round(
        4
    )

    return {"combined": combined, "shopify_orders": shopify_orders}


#### INTERFACE ####
date_selector_area = st.container(vertical_alignment="center")
df_area = st.container()
raw_df_area = st.container()
date_from_col, date_to_col, days_of_sale_col, button_col = date_selector_area.columns(
    [3, 3, 2, 2]
)
date_from = date_from_col.date_input(
    label="start date", value=datetime.now() - timedelta(days=181)
)
date_to = date_to_col.date_input(
    label="end date",
    value=datetime.now() - timedelta(days=1),
    max_value=datetime.now() - timedelta(days=1),
)
days_of_sale = days_of_sale_col.number_input(
    label="days to cover", value=49, key="days_of_sale", width=100
)

if button_col.button("Get Data"):
    st.session_state.dfs = process_data(date_from, date_to)
if "dfs" in st.session_state:
    calculated = st.session_state.dfs["combined"].copy()
    units_col = f"Units needed for {days_of_sale} days"
    calculated[units_col] = calculated["avg corrected"] * days_of_sale
    calculated = calculated.sort_values(units_col, ascending=False)
    df_area.dataframe(
        calculated,
        hide_index=True,
        column_config={
            "ISR": st.column_config.NumberColumn(
                format="percent", help="long-term in-stock rate"
            ),
            "ISR_short": st.column_config.NumberColumn(
                format="percent", help="short-term in-stock rate"
            ),
        },
    )

    raw_df_area.expander(label="Show raw order data").dataframe(
        st.session_state.dfs["shopify_orders"], hide_index=True
    )
