from pydantic import BaseModel, Field

from app.core.schemas import Password, PhoneNumber, ReadSchema
from app.modules.auth.enums import VerificationPurpose


class PhoneCheck(BaseModel):
    """Kirishning birinchi qadami: raqam yuboriladi, boshqa hech narsa emas."""

    phone: PhoneNumber


class PhoneCheckResult(ReadSchema):
    """Mijoz keyin qaysi ekranni ko'rsatishini shu javob hal qiladi.

    Bu yerda ataylab token ham, foydalanuvchi haqidagi ma'lumot ham yo'q — bu
    autentifikatsiya emas, faqat yo'nalish.
    """

    phone: str
    registered: bool
    password_required: bool
    # True when sign-up needs a code sent to the number's Telegram first.
    verification_required: bool = False


class PhoneRegister(BaseModel):
    """Ikkinchi qadam, yangi raqam uchun: qolgan ma'lumot shu yerda kiritiladi.

    `password` ixtiyoriy. Berilsa, keyingi kirishlarda o'sha raqam uchun parol
    talab qilinadi; berilmasa, kirish uchun telefon raqamning o'zi yetarli.
    """

    phone: PhoneNumber
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    password: Password | None = None
    district_id: int | None = None
    # `POST /v1/auth/phone/verify` dan olingan; tasdiqlash yoqilgan bo'lsa majburiy.
    verification_token: str | None = Field(default=None, max_length=64)


class PhoneLogin(BaseModel):
    """Mavjud raqam bilan kirish.

    `password` bu yerda `Password` emas: hisobda saqlangan eski parol yangi
    uzunlik qoidasiga mos kelmasligi mumkin, va uzunlikni bu yerda rad etish
    "parol noto'g'ri" javobidan boshqa ma'no bermaydi.
    """

    phone: PhoneNumber
    password: str | None = Field(default=None, max_length=128)
    # Paroli yo'q akkaunt uchun: raqam kod bilan tasdiqlangani.
    verification_token: str | None = Field(default=None, max_length=64)


class PasswordChange(BaseModel):
    """Parol hali o'rnatilmagan bo'lsa `current_password` talab qilinmaydi."""

    current_password: str | None = Field(default=None, max_length=128)
    new_password: Password


class StaffLogin(BaseModel):
    """Hodimlar telefon raqami bilan emas, berilgan login bilan kiradi."""

    login: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=1, max_length=128)


class TelegramLogin(BaseModel):
    """Mini App ochilganda Telegram bergan `initData` satri, o'zgartirilmagan holda.

    Bu satr imzolangan, shuning uchun uni qismlarga ajratib yuborish mumkin emas:
    imzo aynan shu ko'rinish uchun hisoblangan.
    """

    init_data: str = Field(min_length=1, max_length=4096)


class TelegramContactShare(BaseModel):
    """`requestContact` javobi, o'zgartirilmagan holda.

    Imzo aynan shu satr uchun hisoblangan, shuning uchun uni qismlarga ajratib
    yuborish mumkin emas — raqamni alohida yuborish tekshiruvni yo'q qiladi.
    """

    contact_data: str = Field(min_length=1, max_length=4096)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(ReadSchema):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user_id: int
    must_change_password: bool = False
    # `false` faqat ismi yo'q holda yaratilgan akkauntlarda bo'ladi — mijoz
    # shunda `/complete-profile` ekranini ko'rsatadi.
    profile_completed: bool = True


class PhoneCodeRequest(BaseModel):
    """Telegram orqali tasdiqlash kodini so'rash."""

    phone: PhoneNumber
    purpose: VerificationPurpose


class PhoneCodeSent(ReadSchema):
    """Kod yuborildi. Keyingi kodni `resend_after_seconds` dan keyin so'rash mumkin."""

    resend_after_seconds: int
    expires_in_seconds: int


class PhoneCodeVerify(BaseModel):
    phone: PhoneNumber
    purpose: VerificationPurpose
    code: str = Field(min_length=4, max_length=8, pattern=r"^\d+$")


class PhoneVerified(ReadSchema):
    """Bir martalik token: shu raqam va shu maqsad uchun, 15 daqiqa amal qiladi."""

    verification_token: str


class PasswordReset(BaseModel):
    """Parolni unutganda: raqam kod bilan tasdiqlangach, yangi parol o'rnatiladi."""

    phone: PhoneNumber
    verification_token: str = Field(min_length=1, max_length=64)
    new_password: Password
