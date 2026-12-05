"""Pydantic models keep form validation in Python."""

from decimal import Decimal

from pydantic import BaseModel, EmailStr, Field, feild_validator


class CheckoutForm(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    address: str = Field(min_length=10, max_length=500)


class ProductForm(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=2000)
    price: Decimal = Field(ge=0, decimal_places=2)
    image_url: str = Field(default="", max_length=500)
    category_id: int = Field(gt=0)
    is_active: bool = True

class _PersonFields(BaseModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=80)
    phone_number: str = Field(default="", max_length=30)

    @field_validator("first_name", "last_name", "phone_number", mode="before")
    @classmethod
    def strip_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class RegisterForm(_PersonFields):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    confirm_password: str

    def passwords_match(self):
        return self.password == self.confirm_password


class ProfileForm(_PersonFields):
    email: EmailStr


class AdminCustomerForm(ProfileForm):
    password: str = Field(default="", max_length=128)