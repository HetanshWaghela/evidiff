"""Sample app using pydantic v1 API — to be migrated to v2."""

from pydantic import BaseModel


class User(BaseModel):
    name: str
    age: int
    email: str = ""


class Order(BaseModel):
    order_id: str
    user_name: str
    amount: float
    paid: bool = False


def serialize_user(user: User) -> dict:
    """Serialize user using v1 .dict() method."""
    return user.dict()


def serialize_user_json(user: User) -> str:
    """Serialize user to JSON string using v1 .json() method."""
    return user.json()


def clone_user(user: User) -> User:
    """Clone a user using v1 .copy() method."""
    return user.copy(deep=True)


def load_user(data: dict) -> User:
    """Load a user from a dict using v1 parse_obj( classmethod."""
    return User.parse_obj(data)


def load_user_from_json(json_str: str) -> User:
    """Load a user from JSON string using v1 parse_raw( classmethod."""
    return User.parse_raw(json_str)


def get_order_dict(order: Order) -> dict:
    """Get order as dict using v1 .dict() method."""
    return order.dict()
