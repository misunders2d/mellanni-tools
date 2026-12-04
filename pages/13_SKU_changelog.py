import streamlit as st
import pandas as pd
import pandas_gbq
import datetime
import re, time
from modules import formatting as ff
from modules import gcloud_modules as gc
from google.api_core.exceptions import NotFound

st.set_page_config(
    page_title="SKU changelog",
    page_icon="media/logo.ico",
    layout="wide",
    initial_sidebar_state="collapsed",
)

markets_access: dict = {
    "ruslan@mellanni.com": ["CA", "US"],
    "vova@mellanni.com": ["CA", "US"],
    "sergey@mellanni.com": ["CA", "US", "UK", "Target", "Shopify"],
    "2djohar@gmail.com": ["CA", "US", "UK", "Target", "Shopify"],
    "oleksandr@mellanni.com": ["US"],
    "bohdan@mellanni.com": ["US"],
    "vitalii@mellanni.com": ["US", "CA"],
    "reymond@mellanni.com": ["US"],
    "olha@mellanni.com": ["UK", "DE", "FR", "ES", "IT"],
    "natalie@mellanni.com": ["WM", "Target", "Shopify"],
    "andreia@mellanni.com": ["WM", "Target", "Shopify"],
}

from login import require_login

require_login()
if not st.user.email in markets_access:
    st.stop()

NUM_DAYS = 60

change_types = [
    "Price increase",
    "Price decrease",
    "Main image update",
    "Secondary images update",
    "Title change",
    "Bulletpoints change",
    "Search terms/backend change",
    "Negative review removal",
    "Coupon activated",
    "Coupon deactivated",
    "Discount (promo)",
    "EBC created",
    "EBC changed",
    "Blocked/Suspended",
    "Unblocked/Unsuspended",
    "Video added/Updated",
    "PPC budget increased",
    "PPC budget decreased",
    "Removed from parent",
    "Added to parent",
    "Rebate started",
    "Rebate finished",
    "LD",
    "BD",
    "SMPC",
]
markets_match: dict = {
    "dictionaries": {
        "US": "`auxillary_development.dictionary`",
        "CA": "`auxillary_development.dictionary_ca`",
        "DE": "`auxillary_development.dictionary_eu`",
        "FR": "`auxillary_development.dictionary_eu`",
        "ES": "`auxillary_development.dictionary_eu`",
        "IT": "`auxillary_development.dictionary_eu`",
        "UK": "`auxillary_development.dictionary_uk`",
        "WM": "`auxillary_development.dictionary`",
        "Target": "`auxillary_development.dictionary`",
        "Shopify": "`auxillary_development.dictionary`",
    },
    "changelogs": {
        "US": "`auxillary_development.sku_changelog`",
        "CA": "`auxillary_development.sku_changelog_ca`",
        "DE": "`auxillary_development.sku_changelog_de`",
        "FR": "`auxillary_development.sku_changelog_fr`",
        "ES": "`auxillary_development.sku_changelog_es`",
        "IT": "`auxillary_development.sku_changelog_it`",
        "UK": "`auxillary_development.sku_changelog_uk`",
        "WM": "`auxillary_development.dictionary_wm`",
        "Target": "`auxillary_development.dictionary_tgt`",
        "Shopify": "`auxillary_development.dictionary_shp`",
    },
}
allowed_markets = [
    x
    for x in markets_match["dictionaries"].keys()
    if x in markets_access.get(st.user.email, [])
]


@st.cache_data(ttl=3600)
def pull_dictionary(marketplace: str = "US") -> pd.DataFrame:
    columns = ", ".join(["sku", "asin", "collection", "size", "color"])
    dictionary_report = markets_match["dictionaries"].get(marketplace)
    query = f"SELECT {columns} FROM {dictionary_report}"
    return gc.query_df(query)


@st.cache_data(ttl=600, show_spinner=False)
def pull_changes(
    marketplace: str = "US",
    start: datetime.date = (
        pd.to_datetime("today") - pd.Timedelta(days=NUM_DAYS)
    ).date(),
    end: datetime.date = pd.to_datetime("today").date(),
) -> pd.DataFrame:
    columns = ", ".join(["date", "sku", "change_type", "notes"])
    report = markets_match["changelogs"].get(marketplace)
    query = f'SELECT {columns} FROM {report} WHERE DATE(date) >= DATE("{start}") AND DATE(date) <= DATE("{end}")'
    try:
        return gc.query_df(query)
    except NotFound:
        return pd.DataFrame(columns=["date", "sku", "change_type", "notes"])


def summarize_changes(changes: pd.DataFrame) -> pd.DataFrame:
    pivot = changes.pivot_table(
        values=["sku", "change_type", "date", "notes"],
        index=["collection"],
        aggfunc={
            "sku": lambda x: len(x.unique()),
            "change_type": lambda x: ", ".join(x.unique().tolist()),
            "date": lambda x: min(x) + " - " + max(x),
            "notes": lambda x: ", ".join(x.unique().tolist()),
        },
    ).reset_index()
    pivot = pivot.rename(columns={"date": "date range", "sku": "# of skus affected"})
    return pivot


def generate_skus(
    collections: list, sizes: list, colors: list, dictionary: pd.DataFrame
) -> None:
    mask = dictionary["collection"].isin(collections)
    if sizes:
        mask &= dictionary["size"].isin(sizes)
    if colors:
        mask &= dictionary["color"].isin(colors)
    return dictionary[mask]["sku"].unique().tolist()


def generate_collections_from_skus(skus: list, dictionary: pd.DataFrame) -> list:
    collections = (
        dictionary[dictionary["sku"].isin(skus)]["collection"].unique().tolist()
    )
    return collections


def add_changes(
    skus: list,
    change_type: str,
    notes: str,
    marketplace: str = "US",
    date: datetime.date = (pd.to_datetime("today")).date(),
) -> None:
    changes_df = pd.DataFrame(
        {"date": date, "sku": skus, "change_type": change_type, "notes": notes}
    ).astype(str)
    target_report = markets_match["changelogs"].get(marketplace).replace("`", "")
    with gc.gcloud_connect() as client:
        pandas_gbq.to_gbq(
            changes_df,
            target_report,
            if_exists="append",
            bigquery_client=client,
            progress_bar=False,
        )
    pull_changes.clear()
    st.toast("Changes saved to BigQuery")
    st.balloons()
    time.sleep(2)
    st.session_state.pop("warning", None)
    st.rerun()


markets_row = st.container()
selectors_row = st.container()
summary_area = st.container()
df_area = st.container()

marketplace_col, date_col, change_type_col, button_col = markets_row.columns(
    [3, 1, 2, 1]
)
marketplace = marketplace_col.radio(
    "Select marketplace", allowed_markets, horizontal=True
)

if marketplace == "Shopify":
    change_types.extend(
        [
            "MSRP set as Sale Price + discount coupon to standard",
            "Prices back to Standard from MSRP, coupon off",
        ]
    )
elif marketplace == "WM":
    change_types.extend(
        ["Spec file upload", "Unpublished - OOS", "Published - Back in Stock"]
    )
elif marketplace in ("UK", "DE", "FR", "ES", "IT"):
    change_types.extend(
        [
            "TOP DEAL STARTED",
            "TOP DEAL ENDED",
            "BEST DEAL STARTED",
            "BEST DEAL ENDED",
            "OUTLET DEAL STARTED",
            "OUTLET DEAL ENDED",
            "PED started",
            "PED ended",
            "SALE started",
            "SALE ended",
        ]
    )
change_types = sorted(change_types)
change_types.append("Other, please specify in notes")

change_type = change_type_col.selectbox(
    "Select a change", options=change_types, index=len(change_types) - 1
)
notes = change_type_col.text_input("Add notes, if necessary")
change_date = date_col.date_input("Date of the change", value="today")
add_button = button_col.button("Add changes", type="primary")

changes = pull_changes(marketplace=marketplace)
dictionary = pull_dictionary(marketplace=marketplace)
changelog = pd.merge(changes, dictionary, how="left", on="sku")
pivot = summarize_changes(changelog)
result = ff.prepare_for_export([changelog], ["changes"])
st.download_button("Download changes", result, file_name="sku_changelog.xlsx")

collection_list, size_list, color_list, sku_list = selectors_row.columns([2, 1, 1, 2])
collections_filtered = sorted(dictionary["collection"].sort_values().unique().tolist())
collections = collection_list.multiselect("Collection", collections_filtered)

sizes_filtered = sorted(
    dictionary[dictionary["collection"].isin(collections)]["size"]
    .sort_values()
    .unique()
)
sizes = size_list.multiselect("Size", sizes_filtered)

colors_filtered = (
    dictionary[
        (dictionary["collection"].isin(collections)) & (dictionary["size"].isin(sizes))
    ]["color"]
    .sort_values()
    .unique()
)
colors = color_list.multiselect("Color", colors_filtered)

skus_filtered = generate_skus(collections, sizes, colors, dictionary)

skus = sku_list.text_area(
    f"SKUs ({len(skus_filtered)} selected)", value=", ".join(skus_filtered)
)
skus = [x.strip() for x in re.split("\n|,|;|\t", skus) if x.strip()]
collections_from_skus = generate_collections_from_skus(skus, dictionary)

summary_area.write(f"Summary of latest changes for the past {NUM_DAYS} days")
df_area.dataframe(pivot, hide_index=True)
collections_str = "\n".join(collections_from_skus)
warning_text = f"""You are about to commit the following changes to {marketplace} changelog:
Change: {change_type},
Notes: {notes},
Change date: {change_date}
{len(skus)} skus impacted, including the following collections: {collections_str}
"""

if add_button and skus:
    st.session_state.warning = True
if "warning" in st.session_state and skus:
    st.text_area("Warning", value=warning_text, disabled=True, height=400)
    if st.button("Confirm"):
        add_changes(skus, change_type, notes, marketplace, change_date)
