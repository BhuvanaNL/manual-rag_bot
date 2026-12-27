import logging
from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status

logger = logging.getLogger('manuvault')

def custom_exception_handler(exc, context):
    """
    Standardizes DRF error responses to always return {"detail": ...}
    and intercepts unhandled server errors to return JSON 500 without leaking stack traces.
    """
    # Call REST framework's default exception handler first to get the standard error response.
    response = exception_handler(exc, context)

    if response is not None:
        # Standardize structure to {"detail": message}
        if isinstance(response.data, dict) and 'detail' not in response.data:
            # Flatten errors if list or dict
            first_key = next(iter(response.data))
            val = response.data[first_key]
            if isinstance(val, list) and len(val) > 0:
                detail_msg = f"{first_key}: {val[0]}"
            else:
                detail_msg = f"{first_key}: {val}"
            response.data = {'detail': detail_msg}
        elif isinstance(response.data, list) and len(response.data) > 0:
            response.data = {'detail': str(response.data[0])}
        return response

    # Unhandled exception
    view_name = context.get('view', None)
    logger.exception(f"Unhandled server error in view {view_name}: {exc}")

    return Response(
        {'detail': 'An unexpected error occurred while processing your request. Please try again or contact support.'},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR
    )

