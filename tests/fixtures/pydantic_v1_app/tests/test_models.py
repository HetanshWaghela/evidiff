"""Tests for models module — passes with pydantic v2 method names after migration."""

import json

from models import (
    User,
    Order,
    serialize_user,
    serialize_user_json,
    clone_user,
    load_user,
    load_user_from_json,
    get_order_dict,
)


def test_serialize_user() -> None:
    user = User(name="Alice", age=30, email="alice@example.com")
    data = serialize_user(user)
    assert data["name"] == "Alice"
    assert data["age"] == 30
    assert data["email"] == "alice@example.com"


def test_serialize_user_json() -> None:
    user = User(name="Bob", age=25)
    json_str = serialize_user_json(user)
    parsed = json.loads(json_str)
    assert parsed["name"] == "Bob"
    assert parsed["age"] == 25


def test_clone_user() -> None:
    user = User(name="Carol", age=22)
    cloned = clone_user(user)
    assert cloned.name == user.name
    assert cloned.age == user.age
    assert cloned is not user


def test_load_user() -> None:
    data = {"name": "Dave", "age": 40, "email": "dave@example.com"}
    user = load_user(data)
    assert user.name == "Dave"
    assert user.age == 40


def test_load_user_from_json() -> None:
    json_str = '{"name": "Eve", "age": 35}'
    user = load_user_from_json(json_str)
    assert user.name == "Eve"
    assert user.age == 35


def test_get_order_dict() -> None:
    order = Order(order_id="ord_001", user_name="Alice", amount=99.99, paid=True)
    data = get_order_dict(order)
    assert data["order_id"] == "ord_001"
    assert data["paid"] is True
