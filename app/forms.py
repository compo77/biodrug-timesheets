from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    SubmitField,
    TimeField,
)
from wtforms.fields import SelectChoice
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    NumberRange,
    Optional,
)

from .models import LEAVE_TYPE_LABELS, WORK_TYPE_LABELS, LeaveType, Role, WorkType


def _choices(enum_cls, labels):
    return [SelectChoice(m.value, labels[m]) for m in enum_cls]


class LoginForm(FlaskForm):
    email = StringField("E-mail", validators=[DataRequired(), Email()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log in")


class ChangePasswordForm(FlaskForm):
    current_password = PasswordField("Current password", validators=[DataRequired()])
    new_password = PasswordField("New password", validators=[DataRequired(), Length(min=8)])
    confirm = PasswordField(
        "Confirm new password",
        validators=[DataRequired(), EqualTo("new_password", message="Passwords do not match.")],
    )
    submit = SubmitField("Change password")


class TimeEntryForm(FlaskForm):
    work_date = DateField("Date", validators=[DataRequired()])
    start_time = TimeField("Start of work", validators=[DataRequired()])
    end_time = TimeField("End of work", validators=[DataRequired()])
    break_minutes = IntegerField(
        "Break (minutes)", default=0, validators=[NumberRange(min=0, max=600)]
    )
    work_type = SelectField(
        "Work type", choices=_choices(WorkType, WORK_TYPE_LABELS), validators=[DataRequired()]
    )
    note = StringField("Note", validators=[Optional(), Length(max=500)])
    submit = SubmitField("Save")


class LeaveRequestForm(FlaskForm):
    leave_type = SelectField(
        "Type of absence", choices=_choices(LeaveType, LEAVE_TYPE_LABELS), validators=[DataRequired()]
    )
    start_date = DateField("From", validators=[DataRequired()])
    end_date = DateField("To", validators=[DataRequired()])
    note = StringField("Note", validators=[Optional(), Length(max=500)])
    submit = SubmitField("Submit request")


class DecisionForm(FlaskForm):
    decision_note = StringField("Decision note", validators=[Optional(), Length(max=500)])


class CancelForm(FlaskForm):
    """Empty form that only carries the CSRF token for POST actions."""


class UserForm(FlaskForm):
    email = StringField("E-mail", validators=[DataRequired(), Email(), Length(max=255)])
    full_name = StringField("Full name", validators=[DataRequired(), Length(max=120)])
    password = PasswordField(
        "Password (required for new users, leave empty to keep the current one)",
        validators=[Optional(), Length(min=8)],
    )
    role = SelectField(
        "Role",
        choices=[SelectChoice(Role.EMPLOYEE.value, "Employee"), SelectChoice(Role.ADMIN.value, "Administrator")],
    )
    vacation_days_per_year = IntegerField(
        "Vacation entitlement (days / year)", default=20, validators=[NumberRange(min=0, max=100)]
    )
    is_active_employee = BooleanField("Active", default=True)
    submit = SubmitField("Save")
