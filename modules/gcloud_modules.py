from io import BytesIO

import gdown
import pandas as pd
import streamlit as st
from google.cloud import bigquery
from google.oauth2 import service_account


def gdownload(file_id):
    buf = BytesIO()
    _ = gdown.download(id=file_id, output=buf)
    buf.seek(0)
    return buf


def gcloud_connect():
    key_path = service_account.Credentials.from_service_account_info(
        st.secrets["gcp_service_account"]
    )
    client = bigquery.Client(project="mellanni-project-da", credentials=key_path)
    return client


def list_projects():
    client = gcloud_connect()
    # projects = [x.project_id for x in client.list_projects()]
    sections = [x.dataset_id for x in client.list_datasets()]
    table_list = {
        section: [x.table_id for x in client.list_tables(section)]
        for section in sections
    }
    client.close()
    return table_list


def query_df(query: str, job_config=None) -> pd.DataFrame:
    """Run one BigQuery query and return the result as a DataFrame."""
    with gcloud_connect() as client:
        return client.query(query, job_config=job_config).to_dataframe()


def pull_dictionary(
    combine: bool = False, market: str = "US", full: bool = False, cols=None
) -> pd.DataFrame:
    """Dictionary cached per session. The default call (US, short columns) is the
    shared `st.session_state.dictionary`; other argument sets get their own key."""
    default = not combine and market == "US" and not full
    key = "dictionary" if default else f"dictionary_{market}_{combine}_{full}_{cols}"
    if key not in st.session_state:
        st.session_state[key] = query_dictionary(combine, market, full, cols)
    return st.session_state[key].copy()


@st.cache_data(ttl=3600, show_spinner=False)
def query_dictionary(
    combine: bool = False, market: str = "US", full: bool = False, cols=None
) -> pd.DataFrame:
    """Dictionary straight from BigQuery, no session state; shared by all users for an hour."""
    if not full:
        columns = "sku,asin,fnsku,upc,collection,sub_collection,size,color,short_title"
    elif not cols:
        columns = "*"
    else:
        columns = cols
    dicts_dict = {
        "US": "`auxillary_development.dictionary`",
        "CA": "`auxillary_development.dictionary_ca`",
        "EU": "`auxillary_development.dictionary_eu`",
        "UK": "`auxillary_development.dictionary_uk`",
    }
    query = f"SELECT {columns} FROM {dicts_dict[market]}"
    sql_us = f"""SELECT {columns} FROM `auxillary_development.dictionary`"""
    sql_ca = f"""SELECT {columns} FROM `auxillary_development.dictionary_ca`"""
    sql_eu = f"""SELECT {columns} FROM `auxillary_development.dictionary_eu`"""
    sql_uk = f"""SELECT {columns} FROM `auxillary_development.dictionary_uk`"""

    with gcloud_connect() as client:
        if not combine:
            dictionary = client.query(query).to_dataframe()
        else:
            dictionary_us_job = client.query(sql_us)
            dictionary_us = dictionary_us_job.to_dataframe()

            dictionary_ca_job = client.query(sql_ca)
            dictionary_ca = dictionary_ca_job.to_dataframe()

            dictionary_eu_job = client.query(sql_eu)
            dictionary_eu = dictionary_eu_job.to_dataframe()

            dictionary_uk_job = client.query(sql_uk)
            dictionary_uk = dictionary_uk_job.to_dataframe()
            dictionary = pd.concat(
                [dictionary_us, dictionary_eu, dictionary_uk, dictionary_ca]
            )

    dictionary = dictionary.loc[~dictionary["fnsku"].isin(["bundle", "none", "FBM"])]
    dictionary["collection"] = dictionary.loc[:, "collection"].str.replace(
        "1800", "Iconic"
    )
    dictionary["sub_collection"] = dictionary.loc[:, "sub_collection"].str.replace(
        "1800", "Iconic"
    )
    return dictionary


def gcloud_daterange(
    client,
    report="auxillary_development",
    table="business_report",
    start=None,
    end=None,
    columns="*",
):
    if isinstance(columns, list):
        cols = "`" + "`,`".join(columns) + "`"
    else:
        cols = columns
    if any([start is None, end is None]):
        query = f"""
        SELECT {cols}
        FROM `{report}.{table}`"""
    else:
        query = f'''
        SELECT {cols}
        FROM `{report}.{table}`
        WHERE date >= "{start}"
        AND date <= "{end}"'''
    query_job = client.query(query)  # Make an API request.
    data = query_job.result().to_dataframe()
    client.close()
    return data


def get_last_date(client, report="reports", table="business_report"):
    date_cols = {
        "all_listing_report": "date",
        "all_orders": "purchase_date",
        "fba_inventory": "date",
        "fba_returns": "return_date",
        "fee_preview": "date",
        "inventory": "Date",
        "promotions": "shipment_date",
        "storage_fee": "date",
        "business_report": "date",
    }
    column = date_cols[table]
    query = f"""
        SELECT {column}
        FROM `{report}.{table}`
        ORDER BY `{column}` DESC
        LIMIT 1
    """
    query_job = client.query(query)  # Make an API request.
    date = query_job.result().to_dataframe().values[0][0]  # get results from query
    try:
        date = date.strftime("%Y-%m-%d")
    except Exception as e:
        print(e)
    return date


def normalize_columns(df):
    import re

    pattern = "^([0-9].)"
    new_cols = [
        x.strip()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("?", "")
        .replace(",", "")
        .replace(".", "")
        .replace("/", "_")
        .replace("(", "")
        .replace(")", "")
        .lower()
        for x in df.columns
    ]
    new_cols = [
        (
            re.sub(pattern, "_" + re.findall(pattern, x)[0], x)
            if re.findall(pattern, x)
            else x
        )
        for x in new_cols
    ]
    df.columns = new_cols
    date_cols = [x for x in df.columns if "date" in x.lower()]
    if date_cols != []:
        df[date_cols] = df[date_cols].astype("str")
        df = df.sort_values(date_cols, ascending=True)
    float_cols = [x for x in df.select_dtypes("float64").columns]
    int_cols = [x for x in df.select_dtypes("int64").columns]
    df[float_cols] = df[float_cols].astype("float32")
    df[int_cols] = df[int_cols].astype("int32")
    return df
