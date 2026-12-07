import html

import streamlit as st

from rag import answer as rag

st.set_page_config(page_title="MXene Literature Q&A", page_icon="🔬", layout="centered")

st.markdown(
    """
    <style>
      .block-container {max-width: 820px; padding-top: 2.5rem;}
      .src {border-left: 3px solid #4f6bed; padding: .1rem .9rem; margin: .5rem 0;
            background: rgba(79,107,237,.07); border-radius: 0 6px 6px 0;}
      .src b {font-size: .9rem;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("MXene gas-sensing literature Q&A")
st.caption("Answers come only from the indexed papers and cite the paper and page.")

try:
    _, chunks = rag._store()
except FileNotFoundError as error:
    st.error(str(error))
    st.stop()

@st.cache_data(show_spinner=False)
def ask(question, k, index_stamp):
    """Cached per question and index version: moving the slider must not re-call Gemini for a repeat."""
    return rag.answer(question, k)


index_stamp = (rag.index.DATA_DIR / "chunks.json").stat().st_mtime_ns

with st.sidebar:
    st.metric("Papers indexed", len({c["paper"] for c in chunks}))
    k = st.slider("Passages retrieved", 3, 10, 5)
    st.caption("More passages give the model more to cite, but add noise.")

question = st.text_input(
    "Ask a question",
    placeholder="e.g. How does humidity affect the response of Ti3C2Tx sensors?",
)

if question.strip():
    try:
        with st.spinner("Searching papers..."):
            result = ask(question.strip(), k, index_stamp)
    except Exception as error:  # Gemini quota, network or 503: show a message, not a stack trace
        st.error(f"Could not get an answer: {error}")
        st.stop()

    st.subheader("Answer")
    # Model output follows untrusted PDF text: no Markdown, so no images or links it was tricked into writing.
    # One line of HTML (no blank lines) keeps Streamlit from parsing the rest as Markdown.
    st.markdown(f"<div>{html.escape(result['answer']).replace(chr(10), '<br>')}</div>", unsafe_allow_html=True)

    shown = result["cited"] or result["sources"]
    st.subheader("Sources cited" if result["cited"] else "Closest passages (not cited)")
    for src in shown:
        with st.expander(f"{src['paper']} — page {src['page']}  (match {src['score']:.2f})"):
            st.markdown(f"<div class='src'>{html.escape(src['text'])}</div>", unsafe_allow_html=True)
