import os
import time
from typing import List, Literal, TypedDict

import requests
import streamlit as st
from dotenv import load_dotenv
from google.oauth2 import service_account
from sp_api.api import ListingsItems
from sp_api.auth.exceptions import AuthorizationError
from sp_api.base.exceptions import SellingApiException

load_dotenv()

REFRESH_TOKEN_US = os.environ.get(
    "AMZ_REFRESH_TOKEN_US", st.secrets["AMZ_REFRESH_TOKEN_US"]
)
SELLER_ID = os.environ.get("AMZ_SELLER_ID", st.secrets["AMZ_SELLER_ID"])
MARKETPLACE_IDS = MARKETPLACE_IDS = ["ATVPDKIKX0DER"]

positions_mapping = {
    "main_image": "main_product_image_locator",
    "other_image_1": "other_product_image_locator_1",
    "other_image_2": "other_product_image_locator_2",
    "other_image_3": "other_product_image_locator_3",
    "other_image_4": "other_product_image_locator_4",
    "other_image_5": "other_product_image_locator_5",
    "other_image_6": "other_product_image_locator_6",
    "other_image_7": "other_product_image_locator_7",
    "other_image_8": "other_product_image_locator_8",
    "swatch_image": "swatch_product_image_locator",
}

GC_CREDENTIALS = service_account.Credentials.from_service_account_info(
    st.secrets["gcp_service_account"]
)


def get_amazon_credentials():
    credentials = dict(
        refresh_token=REFRESH_TOKEN_US,
        lwa_app_id=os.environ.get("AMZ_CLIENT_ID", st.secrets["AMZ_CLIENT_ID"]),
        lwa_client_secret=os.environ.get(
            "AMZ_CLIENT_SECRET", st.secrets["AMZ_CLIENT_SECRET"]
        ),
    )
    return credentials


def get_access_token():
    LWA_TOKEN_URL = "https://api.amazon.com/auth/o2/token"
    credentials = get_amazon_credentials()

    payload = {
        "grant_type": "refresh_token",
        "refresh_token": credentials["refresh_token"],
        "client_id": credentials["lwa_app_id"],
        "client_secret": credentials["lwa_client_secret"],
    }

    headers = {"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}

    try:
        lwa_response = requests.post(LWA_TOKEN_URL, data=payload, headers=headers)
        lwa_response.raise_for_status()  # Raise an exception for HTTP errors

        lwa_data = lwa_response.json()
        access_token = lwa_data.get("access_token")
        expires_in = lwa_data.get("expires_in")  # Typically 3600 seconds (1 hour)

        if access_token:
            print(
                f"Successfully obtained LWA Access Token. Expires in {expires_in} seconds."
            )
            return access_token
        else:
            print("Failed to get LWA Access Token from response.")

    except requests.exceptions.RequestException as e:
        print(f"Error exchanging refresh token for LWA Access Token: {e}")
        if hasattr(e, "response") and e.response is not None:
            print(f"LWA Response error: {e.response.text}")


def extract_sku_images(listing_details):
    attributes = listing_details.payload.get("attributes")
    if not isinstance(attributes, dict):
        return {}
    image_links = {}
    for position, locator in positions_mapping.items():
        entries = attributes.get(locator)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            link = entry.get("media_location")
            if isinstance(link, str) and link.startswith(("https://", "http://")):
                image_links[position] = link
                break
    return image_links


def get_listing_details(
    sku: str,
    include: List[
        Literal[
            "summaries",
            "attributes",
            "issues",
            "offers",
            "fulfillmentAvailability",
            "procurement",
            "relationships",
            "productTypes",
        ]
    ],
    *,
    raise_on_error: bool = False,
):
    listings_client = ListingsItems(credentials=get_amazon_credentials())
    try:
        response = listings_client.get_listings_item(
            sellerId=SELLER_ID,
            sku=sku,
            marketplaceIds=MARKETPLACE_IDS,
            includedData=include,
        )
    except Exception:
        if raise_on_error:
            raise
        return
    return response


class ImageAttributes(TypedDict, total=False):
    main_product_image_locator: str
    other_product_image_locator_1: str
    other_product_image_locator_2: str
    other_product_image_locator_3: str
    other_product_image_locator_4: str
    other_product_image_locator_5: str
    other_product_image_locator_6: str
    other_product_image_locator_7: str
    other_product_image_locator_8: str
    swatch_product_image_locator: str


def _image_api_error(error: Exception) -> str:
    if isinstance(error, AuthorizationError):
        return f"Amazon rejected the app's SP-API sign-in (HTTP {error.status_code})."
    if isinstance(error, SellingApiException):
        details = [f"HTTP {error.code}"]
        if code := getattr(error, "amzn_code", None):
            details.append(code)
        if request_id := (error.headers or {}).get("x-amzn-RequestId"):
            details.append(f"Amazon request ID {request_id}")
        return ", ".join(details)
    return type(error).__name__


def update_sc_image(
    sku: str,
    product_type: str,
    op: Literal["replace", "delete"] = "replace",
    images: ImageAttributes | None = None,
) -> str:
    if not images:
        return f"ERROR: No images to {op} for {sku}."
    time.sleep(0.2)  # To avoid hitting API rate limits
    target = f"{op.upper()} {sku} ({', '.join(images)})"
    patch_body = {
        "productType": product_type,
        "patches": [
            {
                "op": op,
                "path": f"/attributes/{position}",
                "value": [{"media_location": link}],
            }
            for position, link in images.items()
        ],
    }

    try:
        listings_client = ListingsItems(credentials=get_amazon_credentials())
        response = listings_client.patch_listings_item(
            sellerId=SELLER_ID, sku=sku, marketplaceIds=MARKETPLACE_IDS, body=patch_body
        )
    except Exception as error:
        return f"ERROR: {target}. Submission unconfirmed. {_image_api_error(error)}"

    payload = response.payload or {}
    status = payload.get("status")
    if status == "ACCEPTED":
        outcome = "ACCEPTED for processing. Verify the image on Amazon after processing."
    elif status == "INVALID":
        outcome = "ERROR: Amazon rejected the submission (INVALID)."
    else:
        outcome = (
            f"ERROR: Amazon did not confirm acceptance (status: {status or 'missing'})."
        )

    details = [f"{target}. {outcome}"]
    if submission_id := payload.get("submissionId"):
        details.append(f"Submission ID {submission_id}")
    if request_id := (response.headers or {}).get("x-amzn-RequestId"):
        details.append(f"Amazon request ID {request_id}")
    for issue in payload.get("issues") or []:
        details.append(
            " ".join(
                str(issue[field])
                for field in ("severity", "code", "message")
                if issue.get(field)
            )
        )
    return "\n\n".join(details)


def push_images_to_amazon(
    skus: list, images_to_push: dict, action: Literal["replace", "delete"] = "replace"
) -> list[str]:

    image_paths = {
        positions_mapping[position]: link
        for position, link in images_to_push.items()
        if position in positions_mapping
    }
    if not skus:
        return ["ERROR: No SKUs match the selected product, color and size."]
    if not image_paths:
        return ["ERROR: No recognized Amazon image slots to submit."]

    new_links = ImageAttributes(**image_paths)
    results = []
    for sku in skus:
        try:
            response = get_listing_details(
                sku, include=["summaries"], raise_on_error=True
            )
        except Exception as error:
            results.append(f"ERROR: {sku} lookup failed. {_image_api_error(error)}")
            if isinstance(error, AuthorizationError):
                break
            continue

        payload = response.payload if response else {}
        summaries = payload.get("summaries") or []
        product_type = next(
            (
                summary["productType"]
                for summary in summaries
                if summary.get("marketplaceId") == MARKETPLACE_IDS[0]
                and summary.get("productType")
            ),
            None,
        )
        if not product_type:
            results.append(f"ERROR: No Amazon US product type found for {sku}.")
            continue

        results.append(
            update_sc_image(
                sku=sku, product_type=product_type, op=action, images=new_links
            )
        )
    return results


def extract_prices_from_listing(
    listing_details, marketplace_id: str = "ATVPDKIKX0DER"
) -> dict:
    if not listing_details or not getattr(listing_details, "payload", None):
        return {
            "our_price": None,
            "list_price": None,
            "currency": None,
            "product_type": None,
        }

    payload = listing_details.payload
    attrs = payload.get("attributes", {}) or {}

    our_price = None
    currency = None
    marketplace_offers = [
        offer
        for offer in attrs.get("purchasable_offer", []) or []
        if not offer.get("marketplace_id") or offer["marketplace_id"] == marketplace_id
    ]
    preferred_offers = [
        offer
        for offer in marketplace_offers
        if str(offer.get("audience") or "").upper() in {"ALL", "B2C"}
    ]
    fallback_offers = [
        offer
        for offer in marketplace_offers
        if str(offer.get("audience") or "").upper() not in {"ALL", "B2C", "B2B"}
    ]

    # Listings can contain separate B2B and consumer offers. The pricing UI shows
    # Seller Central's consumer price, so prefer ALL/B2C and never use B2B.
    for offer in preferred_offers + fallback_offers:
        schedule = (offer.get("our_price") or [{}])[0].get("schedule") or []
        if schedule:
            our_price = schedule[0].get("value_with_tax")
        if our_price is not None:
            currency = offer.get("currency") or currency
            break

    list_price = None
    for lp in attrs.get("list_price", []) or []:
        if lp.get("marketplace_id") and lp["marketplace_id"] != marketplace_id:
            continue
        list_price = lp.get("value", lp.get("value_with_tax"))
        if not currency:
            currency = lp.get("currency")
        if list_price is not None:
            break

    summaries = payload.get("summaries", []) or []
    product_type = summaries[0].get("productType") if summaries else None

    return {
        "our_price": our_price,
        "list_price": list_price,
        "currency": currency or "USD",
        "product_type": product_type,
    }


def get_sku_prices(sku: str) -> dict:
    response = get_listing_details(sku, include=["attributes", "summaries"])
    prices = extract_prices_from_listing(response)
    prices["sku"] = sku
    prices["found"] = response is not None
    return prices


def update_listing_prices(
    sku: str,
    product_type: str,
    our_price=None,
    list_price=None,
    currency: str = "USD",
    marketplace_id: str = "ATVPDKIKX0DER",
) -> str:
    time.sleep(0.2)
    patches = []
    applied = []

    if our_price is not None:
        patches.append(
            {
                "op": "replace",
                "path": "/attributes/purchasable_offer",
                "value": [
                    {
                        "marketplace_id": marketplace_id,
                        "currency": currency,
                        "our_price": [
                            {"schedule": [{"value_with_tax": float(our_price)}]}
                        ],
                    }
                ],
            }
        )
        applied.append(f"our_price={float(our_price):.2f}")

    if list_price is not None:
        patches.append(
            {
                "op": "replace",
                "path": "/attributes/list_price",
                "value": [
                    {
                        "marketplace_id": marketplace_id,
                        "currency": currency,
                        "value": float(list_price),
                    }
                ],
            }
        )
        applied.append(f"list_price={float(list_price):.2f}")

    if not patches:
        return f"SKIP: no prices provided for {sku}"

    listings_client = ListingsItems(credentials=get_amazon_credentials())
    body = {"productType": product_type, "patches": patches}

    try:
        response = listings_client.patch_listings_item(
            sellerId=SELLER_ID, sku=sku, marketplaceIds=MARKETPLACE_IDS, body=body
        )
        return (
            f"SUCCESS: {sku} status={response.payload['status']} "
            f"({', '.join(applied)})"
        )
    except Exception as e:
        return f"ERROR: failed to update prices for {sku}: {e}"
