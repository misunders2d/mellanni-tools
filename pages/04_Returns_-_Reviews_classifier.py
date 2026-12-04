import pandas as pd
import streamlit as st

from login import require_login
from modules import embed_modules as em
from modules import gcloud_modules as gc
from modules.filter_modules import filter_dictionary

st.set_page_config(
    page_title="Returns and reviews analyzer",
    page_icon="media/logo.ico",
    layout="wide",
    initial_sidebar_state="collapsed",
)


COUNTRIES = ["DE", "GB", "ES", "IT", "FR", "US"]


st.subheader("Negative comments classifier")


require_login()

# initialize dictionary and selectors
date_to = pd.to_datetime("today").date()
date_from = (pd.to_datetime(date_to) - pd.Timedelta(days=10)).date()
with st.spinner("Please wait, preparing data..."):
    dictionary = gc.pull_dictionary(combine=True)
if "labels" not in st.session_state:
    st.session_state["labels"] = em.download_labels()
labels = st.session_state["labels"]

choice = st.radio(
    "Switch between Returns comments and Negative Reviews classifier",
    ["Returns", "Reviews"],
    horizontal=True,
    disabled=True,
)
chart_area, filters_area = st.columns([0.75, 0.25])
country = filters_area.radio(
    "Country",
    options=COUNTRIES,
    index=len(COUNTRIES) - 1,
    horizontal=True,
    label_visibility="hidden",
)
country = "EU" if country in ("DE", "GB", "ES", "IT", "FR") else "US"
start = filters_area.date_input(label="From", value=str(date_from))
end = filters_area.date_input(label="To", value=date_to)

filtered_dictionary = filter_dictionary(
    filters_area, filters_area, filters_area, dictionary=dictionary
)
asins = filtered_dictionary["asin"].unique().tolist()
if not asins:
    filters_area.info("No products match the selected filters")
    st.stop()
asins_str = ", ".join([f'"{asin}"' for asin in asins])


if choice == "Returns":
    query = f"""
                SELECT return_date, asin, quantity, customer_comments
                FROM `mellanni-project-da.reports.fba_returns`
                WHERE asin IN ({asins_str})
                AND
                country_code = "{country}"
                AND
                DATE(return_date) BETWEEN DATE("{start}") AND DATE("{end}")
            """
    if st.button("Analyze returns"):
        with st.spinner(
            f"Please wait, pulling data from {country} for {len(asins)} variations...",
            _cache=True,
        ):
            returns = gc.query_df(query)
        if len(returns[returns["customer_comments"] != "nan"]) > 0:
            returns["customer_comments"] = returns["customer_comments"].astype(str)
            with st.spinner(f"Please wait, analyzing {len(returns)} complaints"):
                embedded_returns = em.get_embedding_df(returns, "customer_comments")
                if embedded_returns is None:
                    st.warning("could not get the table for returns")
                    st.stop()
                label_relevances = em.measure_label_relevance(
                    embedded_returns, "emb", labels, "Return reason"
                )
                reasons = em.assign_top_labels(
                    label_relevances, labels, "Return reason"
                )
                reasons["top reasons"] = reasons["top reasons"].apply(
                    lambda x: x[0] if len(x) > 0 else None
                )
                reasons = pd.merge(
                    reasons,
                    labels,
                    how="left",
                    left_on="top reasons",
                    right_on="Return reason",
                )
                del reasons["emb"]
                del reasons["Return reason"]
                del reasons["top reasons"]
                reasons["Label"] = reasons["Label"].fillna("Unknown")
                summary = (
                    reasons.groupby("Label")["quantity"]
                    .agg("sum")
                    .reset_index()
                    .sort_values("quantity", ascending=False)
                )
                chart_area.bar_chart(data=summary, x="Label", y="quantity")

                reasons = pd.merge(
                    reasons,
                    dictionary.drop_duplicates("asin")[
                        ["asin", "collection", "size", "color"]
                    ],
                    how="left",
                    on="asin",
                )
                st.dataframe(reasons)
        else:
            st.info("No complaints to analyze")
