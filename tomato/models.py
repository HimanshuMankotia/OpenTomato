from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AliasChoices, AwareDatetime, BaseModel, ConfigDict, Field, model_validator


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)


class Point(Body):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Ping(Point):
    captured_at: AwareDatetime | None = Field(
        None, validation_alias=AliasChoices("captured_at", "timestamp")
    )


class Actors(Body):
    riders: int = Field(ge=0, le=500)
    restaurants: int = Field(ge=0, le=100)
    customers: int = Field(ge=0, le=500)
    near: Point
    rider_capacity: int = Field(2, ge=1, le=10)


Money = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2)]


class Item(Body):
    name: str = Field(min_length=1, max_length=120)
    quantity: int = Field(1, ge=1, le=1000, validation_alias=AliasChoices("quantity", "qty"))
    price: Money = Field(validation_alias=AliasChoices("price", "unit_price"))


class Create(Body):
    restaurant_id: UUID
    items: list[Item] = Field(default_factory=list, max_length=100)
    total: Money | None = None
    delivery: Point | None = Field(
        None,
        validation_alias=AliasChoices(
            "delivery", "delivery_location", "dropoff", "dropoff_location", "destination"
        ),
    )
    delivery_lat: float | None = None
    delivery_lng: float | None = None
    prep_minutes: int = Field(20, ge=1, le=240)
    customer_id: UUID | None = None

    @model_validator(mode="after")
    def validate_checkout(self):
        if self.delivery_lat is not None or self.delivery_lng is not None:
            if self.delivery:
                raise ValueError("Use a single destination.")
            self.delivery = Point(lat=self.delivery_lat, lng=self.delivery_lng)
        if self.items:
            amount = sum(item.quantity * item.price for item in self.items)
            if self.total is not None and self.total != amount:
                raise ValueError("Line items do not match total.")
            if amount >= 10**10:
                raise ValueError("Order total too large.")
            self.total = amount
        if not self.total:
            raise ValueError("Provide a positive total or priced items.")
        return self


class Update(Body):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


class PaymentData(Body):
    order_id: UUID
    amount: Money


class Payment(Body):
    id: str = Field(min_length=1, max_length=180)
    type: Literal["payment.succeeded"]
    data: PaymentData


class Ask(Body):
    order_id: UUID
    question: str = Field(
        min_length=1, max_length=400, validation_alias=AliasChoices("question", "message")
    )


class OrderView(BaseModel):
    id: UUID
    status: str
    total: float
    restaurant_id: UUID
    customer_id: UUID
    rider_id: UUID | None
    payment_status: str
    dispatch_status: str
    pickup: Point
    delivery: Point
    rider_location: dict | None
    eta_seconds: int | None
    eta_method: str | None
    created_at: datetime
    updated_at: datetime
    surge: bool
    batch: bool
    stop_number: int | None
    timeline: list[dict]


class Failure(BaseModel):
    error: dict[str, str]


class ActorView(BaseModel):
    id: UUID
    token: str


class RiderView(ActorView):
    capacity: int


class Credentials(BaseModel):
    riders: list[RiderView]
    restaurants: list[ActorView]
    customers: list[ActorView]


class OfferRef(BaseModel):
    order_id: UUID
    offer_id: UUID


class Offer(OfferRef):
    expires_at: datetime
    distance_m: int
    surge: bool
    batch_with: UUID | None
    pickup: Point


class SupportReply(BaseModel):
    order_id: UUID
    status: str
    answer: str
    tools_used: list[str]
    delay_reason: str
    eta_seconds: int | None
    rider_location: dict | None
    selected_tool: str
    router: str
