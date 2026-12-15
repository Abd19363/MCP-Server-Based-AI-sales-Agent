from pydantic import BaseModel, ConfigDict


class ShippingAddressSchema(BaseModel):
    address1: str
    city: str
    province: str
    zip: str
    country: str = "US"


class CustomerProfileUpsert(BaseModel):
    customer_id: str
    name: str
    email: str
    shipping_address: ShippingAddressSchema
    is_default: bool = True


class CustomerProfileResponse(BaseModel):
    customer_id: str
    name: str
    email: str
    shipping_address: ShippingAddressSchema
    is_default: bool = False

    model_config = ConfigDict(from_attributes=True)
