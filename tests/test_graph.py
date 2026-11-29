from unittest.mock import Mock

import pytest
from langchain_core.documents import Document
from langchain_core.messages import AIMessage, HumanMessage

from vissotia_assistant.config import Settings
from vissotia_assistant.graph import build_graph
from vissotia_assistant.rag import GeneratedReply, RagService


def test_graph_routes_to_rental_form() -> None:
    graph = build_graph()
    result = graph.invoke(
        {
            "messages": [HumanMessage(content="Quiero simular un alquiler")],
            "query": "Quiero simular una compra para alquilar",
            "user_profile": "investor",
        },
        {"configurable": {"thread_id": "test-rental"}},
    )
    assert result["route"] == "rental_form"
    assert result["ui_action"] == "open_rental_form"


def test_graph_blocks_private_account_request() -> None:
    rag = Mock(spec=RagService)
    graph = build_graph(rag_service=rag)
    result = graph.invoke(
        {
            "messages": [HumanMessage(content="¿Qué inmuebles tengo guardados?")],
            "query": "¿Qué inmuebles tengo guardados?",
            "user_profile": "professional",
        },
        {"configurable": {"thread_id": "test-private"}},
    )
    assert result["route"] == "safe_response"
    assert "Este asistente público no tiene acceso" in result["answer"]
    assert "[VISSOTIA App](https://vissotia.es/app)" in result["answer"]
    assert result["sources"] == []
    rag.answer.assert_not_called()


@pytest.mark.parametrize("contact", ["persona@example.com", "+34 600 123 456"])
def test_graph_keeps_contact_details_out_of_rag(
    monkeypatch: pytest.MonkeyPatch, contact: str
) -> None:
    namespace = "vissotia_assistant.rag."
    model = Mock()
    model.with_structured_output.return_value = model
    model.invoke.return_value = GeneratedReply(
        answer="Información pública",
        follow_up_questions=["¿Qué información reúne un Proyecto Vivo?"],
    )
    store = Mock()
    document = Document(page_content="Información pública sobre proyectos.")
    store.similarity_search_with_relevance_scores.return_value = [(document, 0.9)]
    monkeypatch.setattr(namespace + "ChatGoogleGenerativeAI", Mock(return_value=model))
    monkeypatch.setattr(namespace + "open_vector_store", Mock(return_value=store))
    settings = Mock(spec=Settings, rag_top_k=5)
    settings.require_api_key.return_value = "test-key"
    rag = RagService(settings=settings)
    graph = build_graph(rag_service=rag)
    config = {"configurable": {"thread_id": "test-contact"}}

    query = f"¿Podéis contactarme en {contact}?"
    result = graph.invoke(
        {"messages": [HumanMessage(content=query)], "query": query, "user_profile": "owner"},
        config,
    )

    assert result["route"] == "safe_response"
    assert "Evita compartir" in result["answer"]
    assert contact not in result["answer"]
    store.similarity_search_with_relevance_scores.assert_not_called()
    model.invoke.assert_not_called()

    query = "¿Qué es un Proyecto Vivo en VISSOTIA?"
    result = graph.invoke({"messages": [HumanMessage(content=query)], "query": query}, config)

    assert result["route"] == "rag"
    assert result["follow_up_questions"] == ["¿Qué información reúne un Proyecto Vivo?"]
    store.similarity_search_with_relevance_scores.assert_called_once()
    model.invoke.assert_called_once()
    generated_messages = model.invoke.call_args.args[0]
    assert all(contact not in message.content for message in generated_messages)


def test_graph_requires_profile() -> None:
    graph = build_graph()
    result = graph.invoke(
        {"messages": [], "query": "¿Qué es Vissotia?"},
        {"configurable": {"thread_id": "test-profile"}},
    )
    assert result["route"] == "clarify"
    assert "Selecciona primero" in result["answer"]


def test_graph_clarifies_isolated_confirmation_without_sources() -> None:
    graph = build_graph()
    result = graph.invoke(
        {
            "messages": [HumanMessage(content="Sí")],
            "query": "Sí",
            "user_profile": "owner",
        },
        {"configurable": {"thread_id": "test-isolated-yes"}},
    )

    assert result["route"] == "clarify"
    assert "No tengo una pregunta" in result["answer"]
    assert result["sources"] == []
    assert result["ui_action"] is None


def test_graph_clarifies_isolated_refusal_without_sources() -> None:
    graph = build_graph()
    result = graph.invoke(
        {
            "messages": [HumanMessage(content="No")],
            "query": "No",
            "user_profile": "owner",
        },
        {"configurable": {"thread_id": "test-isolated-no"}},
    )

    assert result["route"] == "clarify"
    assert "No tengo una pregunta" in result["answer"]
    assert result["sources"] == []


def test_graph_handles_contextual_refusal_without_rag_sources() -> None:
    graph = build_graph()
    result = graph.invoke(
        {
            "messages": [
                AIMessage(content="¿Quieres que continúe?"),
                HumanMessage(content="No"),
            ],
            "query": "No",
            "user_profile": "owner",
        },
        {"configurable": {"thread_id": "test-contextual-no"}},
    )

    assert result["route"] == "clarify"
    assert result["answer"].startswith("Entendido")
    assert result["sources"] == []
