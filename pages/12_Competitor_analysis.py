import streamlit as st
from google import genai
from google.genai import types

from login import require_login
from modules.keepa_modules import extract_asins, get_product_details

st.set_page_config(
    page_title="Competitor analysis",
    page_icon="media/logo.ico",
    layout="wide",
    initial_sidebar_state="collapsed",
)


HEIGHT = 250


require_login()


def generate_prompt(items, props, instructions):
    details = [types.Part(text = instructions)]
    product = ""
    for item in items:
        product += f"Product id: {item}\n"
        product += f'Product brand: {items[item].get("brand")}\n'
        if props.get("title", False):
            product += f'Product title: {items[item].get("title")}\n'
        if props.get("bullet", False):
            product += f'Product features: {items[item].get("bulletpoints")}\n'
        if props.get("description", False):
            product += f'Product description: {items[item].get("description")}\n'
        if props.get("price", False):
            product += f'Product price: {items[item].get("full price")}\n'
            product += f'Product discount: {items[item].get("discount")}\n'
        if props.get("sales", False):
            product += (
                f'Product sales per month: {items[item].get("monthly sales")} units\n\n'
            )
        if not props.get("image", False):
            details.append(types.Part(text = product))
        else:
            product += f'Product image: {items[item].get("image")}\n\n'
            details.append(types.Part( text = product))
            details.append(types.Part(
                    file_data = types.FileData(
                        file_uri = items[item].get("image"),
                        mime_type='image/jpg'))
            )
        product = ""
    return details


def compare_products(details, props):
    st.session_state.result = ""
    props_used = ", ".join([x for x in props if props[x] == True])  # type: ignore
    debug_area.write(
        f"The following props are used: {props_used}"
    )

    client = genai.Client(api_key=st.secrets["GOOGLE_API_KEY"], vertexai=False)
    content = genai.types.Content( parts= details)

    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents = content
    )
    if (
        not response.candidates
        or not response.candidates[0].content
        or not response.candidates[0].content.parts
    ):
        return

    with response_area.chat_message("assistant", avatar="media/logo.ico"):
        parts =response.candidates[0].content.parts
        for part in parts:
            if part.text:
                st.write(part.text)
                st.session_state.result += part.text
    return None


############# MAIN PAGE ##########################
with open("data/instructions.txt", "r") as instr:
    default_instructions = instr.read()
if 'result' not in st.session_state:
    st.session_state['result'] = ''

header_area = st.empty()
debug_area = st.empty()
response_area = st.empty()
asin_col, props_col, instr_col = header_area.columns([2, 1, 5])

props_col.write("Attributes to use")
image_check = props_col.checkbox("Image", value=True, key="IMAGE")
title_check = props_col.checkbox("Title", value=True)
bullet_check = props_col.checkbox("Bulletpoints", value=False)
description_check = props_col.checkbox("Description", value=False)
price_check = props_col.checkbox("Price", value=True)
sales_check = props_col.checkbox("Monthly sales", value=True)
props_names = ["image", "title", "bullet", "description", "price", "sales"]
props_values = [
    image_check,
    title_check,
    bullet_check,
    description_check,
    price_check,
    sales_check,
]
props = dict(zip(props_names, props_values))

if not image_check:
    st.warning("You deselected the image, please update your prompt accordingly!")
    default_instructions = "Tell me about these products"

asins_input = asin_col.text_area(
    "Products",
    placeholder="Enter ASINs or Amazon.com links (up to 5 perferably)",
    height=HEIGHT,
)
instructions = instr_col.text_area(
    "Instructions (ask the bot anything about the products)",
    value=default_instructions,
    height=HEIGHT,
)

if st.button("Analyze"):
    asins = extract_asins(asins_input)

    if len(asins) == 0:
        st.error("No products to research")
    else:
        items = get_product_details(asins)
        details = generate_prompt(items, props, instructions)
        try:
            compare_products(details, props)
        except genai.errors.APIError as e:
            st.error(e)
        st.download_button(
            "Save results",
            data=st.session_state.result,
            file_name="results.md",
            on_click="ignore",
        )
