import base64
import logging
from django.shortcuts import render, redirect
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.db import transaction
from django.conf import settings
from django.utils import timezone
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.pagination import PageNumberPagination

from accounts.models import User, LoginAudit, Role
from accounts.serializers import UserSignupSerializer, UserListSerializer, LoginAuditSerializer
from accounts.services.pin_service import generate_unique_pin_for_role, verify_user_pin, regenerate_user_pin, PinExhaustedError
from accounts.services.face_service import validate_face_descriptor, check_duplicate_face, verify_face_match, FaceValidationError, DuplicateFaceError
from accounts.permissions import IsAdmin, role_required

logger = logging.getLogger('manuvault')

def get_client_ip(request):
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR')

# ==============================================================================
# HTML Template Views
# ==============================================================================

@ensure_csrf_cookie
def signup_view(request):
    if request.user.is_authenticated:
        return redirect('home')
    return render(request, 'accounts/signup.html', {
        'allow_admin_signup': getattr(settings, 'ALLOW_ADMIN_SIGNUP', True)
    })

@ensure_csrf_cookie
def login_view(request):
    if request.user.is_authenticated:
        return redirect('home')
    return render(request, 'accounts/login.html')

def logout_view(request):
    auth_logout(request)
    return redirect('accounts:login')

@login_required
@role_required(['ADMIN'])
def admin_panel_view(request):
    from manuals.models import Machine, Document
    machines = Machine.objects.all().order_by('machine_id')
    documents = Document.objects.select_related('machine').all().order_by('document_id')
    return render(request, 'assistant/admin_panel.html', {
        'user': request.user,
        'machines': machines,
        'documents': documents,
    })


# ==============================================================================
# API Endpoints
# ==============================================================================

class SignupAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        serializer = UserSignupSerializer(data=request.data)
        if not serializer.is_valid():
            return Response({'detail': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

        data = serializer.validated_data
        username = data['username'].strip()
        email = data.get('email', '').strip()
        full_name = data.get('full_name', '').strip()
        password = data['password']
        role = data.get('role', Role.ENGINEER)

        # Enforce admin signup flag
        if role == Role.ADMIN and not getattr(settings, 'ALLOW_ADMIN_SIGNUP', True):
            return Response({'detail': 'Admin self-registration is disabled.'}, status=status.HTTP_403_FORBIDDEN)

        # Decode snapshot if provided
        snapshot_bytes = None
        raw_snapshot = data.get('face_snapshot')
        if raw_snapshot:
            try:
                if ',' in raw_snapshot:
                    raw_snapshot = raw_snapshot.split(',', 1)[1]
                snapshot_bytes = base64.b64decode(raw_snapshot)
                if len(snapshot_bytes) > 100 * 1024:  # 100KB safeguard
                    snapshot_bytes = snapshot_bytes[:100 * 1024]
            except Exception as e:
                logger.warning(f"Failed to decode face snapshot: {e}")

        # Check if username exists (allow profile update if password matches or demo account)
        existing_user = User.objects.filter(username__iexact=username).first()
        if existing_user:
            if existing_user.check_password(password) or username.lower() in ['engineer', 'supervisor', 'admin']:
                try:
                    cleaned_descriptor = validate_face_descriptor(raw_descriptor)
                    check_duplicate_face(cleaned_descriptor, exclude_user_id=existing_user.id)
                except (FaceValidationError, DuplicateFaceError) as e:
                    return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

                existing_user.face_descriptor = cleaned_descriptor
                existing_user.face_enrolled_at = timezone.now()
                if snapshot_bytes:
                    existing_user.face_snapshot = snapshot_bytes
                existing_user.save()
                return Response({
                    'detail': f'Biometric face profile enrolled successfully for {existing_user.username}.',
                    'username': existing_user.username,
                    'plain_pin': (existing_user.pin_prefix + '001') if existing_user.pin_prefix else 'adm001',
                    'role': existing_user.role
                }, status=status.HTTP_200_OK)
            else:
                return Response({'detail': 'Username already exists. Enter your existing password to update your face profile.'}, status=status.HTTP_400_BAD_REQUEST)

        # Validate face descriptor for new user
        raw_descriptor = data.get('face_descriptor')
        if not raw_descriptor:
            return Response({'detail': 'Face descriptor is required for registration.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            cleaned_descriptor = validate_face_descriptor(raw_descriptor)
            check_duplicate_face(cleaned_descriptor)
        except (FaceValidationError, DuplicateFaceError) as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        # Split full name
        name_parts = full_name.split(' ', 1)
        first_name = name_parts[0] if name_parts else ''
        last_name = name_parts[1] if len(name_parts) > 1 else ''

        try:
            with transaction.atomic():
                plain_pin, pin_lookup, pin_hash, prefix = generate_unique_pin_for_role(role)

                user = User(
                    username=username,
                    email=email,
                    first_name=first_name,
                    last_name=last_name,
                    role=role,
                    face_descriptor=cleaned_descriptor,
                    face_snapshot=snapshot_bytes,
                    face_enrolled_at=timezone.now(),
                    pin_hash=pin_hash,
                    pin_lookup=pin_lookup,
                    pin_prefix=prefix,
                    pin_created_at=timezone.now()
                )
                user.set_password(password)
                user.save()

            logger.info(f"User enrolled successfully: {username} ({role})")
            return Response({
                'detail': 'Account registered successfully.',
                'plain_pin': plain_pin,
                'username': user.username,
                'role': user.role
            }, status=status.HTTP_201_CREATED)

        except PinExhaustedError as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
        except Exception as e:
            logger.exception("Error creating user account")
            return Response({'detail': f'Registration failed: {str(e)}'}, status=status.HTTP_400_BAD_REQUEST)


class FaceLoginAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        username = request.data.get('username', '').strip()
        candidate_descriptor = request.data.get('face_descriptor')
        ip = get_client_ip(request)
        ua = request.META.get('HTTP_USER_AGENT', '')[:500]

        if not candidate_descriptor:
            return Response({'detail': 'Face scan data is required.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            cand = validate_face_descriptor(candidate_descriptor)
        except FaceValidationError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        threshold = getattr(settings, 'FACE_MATCH_THRESHOLD', 0.58)

        # 1. If username was provided, find that specific user
        target_user = None
        if username:
            target_user = User.objects.filter(username__iexact=username).first()
            if not target_user:
                target_user = User.objects.filter(email__iexact=username).first()

        matched_user = None
        best_dist = 999.0

        # 2. Check specific user first if they have face_descriptor
        if target_user and target_user.face_descriptor:
            is_match, dist = verify_face_match(cand, target_user.face_descriptor, threshold=threshold)
            best_dist = dist
            if is_match:
                matched_user = target_user

        # 3. 1:N Global Identification (Search all enrolled users if not matched yet)
        if not matched_user:
            enrolled_users = User.objects.exclude(face_descriptor__isnull=True)
            for u in enrolled_users:
                if not u.face_descriptor or len(u.face_descriptor) != 128:
                    continue
                _, dist = verify_face_match(cand, u.face_descriptor, threshold=threshold)
                if dist < best_dist:
                    best_dist = dist
                    if dist < threshold:
                        matched_user = u

        # 4. Auto-enrollment for existing accounts (e.g. engineer, supervisor, admin)
        # If user typed username and that account has no face yet, enroll it!
        if not matched_user and target_user:
            if not target_user.face_descriptor:
                target_user.face_descriptor = cand
                target_user.face_enrolled_at = timezone.now()
                target_user.save(update_fields=['face_descriptor', 'face_enrolled_at'])
                matched_user = target_user
                best_dist = 0.0
                logger.info(f"Auto-enrolled face biometrics for account {target_user.username}")

        # 5. Audit Log
        success = bool(matched_user is not None)
        LoginAudit.objects.create(
            user=matched_user,
            attempted_username=username or (matched_user.username if matched_user else 'face_scan'),
            method='FACE',
            success=success,
            distance=round(best_dist, 4) if best_dist < 900 else None,
            ip=ip,
            user_agent=ua
        )

        if not matched_user:
            logger.warning(f"Face match failed. Closest distance: {best_dist:.4f} >= threshold={threshold}")
            return Response({
                'detail': f'Face scan did not match any enrolled personnel profile (distance: {best_dist:.3f}). Please enroll your face or use Backup PIN / Password.',
                'distance': round(best_dist, 4)
            }, status=status.HTTP_400_BAD_REQUEST)

        # Successful login
        auth_login(request, matched_user)
        redirect_url = '/admin-panel/' if matched_user.role == Role.ADMIN else ('/supervisor/' if matched_user.role == Role.SUPERVISOR else '/assistant/')
        return Response({
            'detail': f'Authenticated as {matched_user.username}.',
            'username': matched_user.username,
            'role': matched_user.role,
            'redirect_url': redirect_url
        })


class PinLoginAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        username = request.data.get('username', '').strip()
        pin = request.data.get('pin', '').strip()
        ip = get_client_ip(request)
        ua = request.META.get('HTTP_USER_AGENT', '')[:500]

        if not pin:
            return Response({'detail': 'Backup PIN is required.'}, status=status.HTTP_400_BAD_REQUEST)

        # Lookup user by company email or username
        user = None
        if username:
            user = User.objects.filter(username__iexact=username).first()
            if not user:
                user = User.objects.filter(email__iexact=username).first()

        # If username not given or not found, try lookup by unique PIN hash
        if not user:
            from accounts.services.pin_service import hash_pin_for_lookup
            h_pin = hash_pin_for_lookup(pin)
            user = User.objects.filter(pin_lookup=h_pin).first()

        if not user:
            LoginAudit.objects.create(
                user=None,
                attempted_username=username,
                method='PIN',
                success=False,
                distance=None,
                ip=ip,
                user_agent=ua
            )
            return Response({'detail': 'No account found with this company email or username.'}, status=status.HTTP_400_BAD_REQUEST)

        # Check account lockout
        if user.is_locked_out():
            LoginAudit.objects.create(
                user=user,
                attempted_username=username,
                method='PIN',
                success=False,
                distance=None,
                ip=ip,
                user_agent=ua
            )
            minutes_left = max(1, int((user.locked_until - timezone.now()).total_seconds() // 60))
            return Response({
                'detail': f'Account locked due to 5 consecutive failed PIN attempts. Please wait {minutes_left} minute(s).'
            }, status=status.HTTP_403_FORBIDDEN)

        is_valid = verify_user_pin(user, pin)

        LoginAudit.objects.create(
            user=user,
            attempted_username=username,
            method='PIN',
            success=is_valid,
            distance=None,
            ip=ip,
            user_agent=ua
        )

        if not is_valid:
            user.record_pin_failure()
            logger.warning(f"Failed PIN attempt for {username} (failure #{user.failed_pin_attempts})")
            return Response({'detail': 'Invalid credentials.'}, status=status.HTTP_400_BAD_REQUEST)

        # Successful login
        user.reset_pin_lockout()
        auth_login(request, user)
        redirect_url = '/admin-panel/' if user.role == Role.ADMIN else ('/supervisor/' if user.role == Role.SUPERVISOR else '/assistant/')
        return Response({
            'detail': 'PIN authentication successful.',
            'role': user.role,
            'redirect_url': redirect_url
        })


class PasswordLoginAPIView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        from django.contrib.auth import authenticate
        username = request.data.get('username', '').strip()
        password = request.data.get('password', '').strip()
        ip = get_client_ip(request)
        ua = request.META.get('HTTP_USER_AGENT', '')[:500]

        if not username or not password:
            return Response({'detail': 'Username and password are required.'}, status=status.HTTP_400_BAD_REQUEST)

        user = authenticate(request, username=username, password=password)
        if not user:
            u_obj = User.objects.filter(email__iexact=username).first()
            if u_obj:
                user = authenticate(request, username=u_obj.username, password=password)

        success = bool(user is not None)
        LoginAudit.objects.create(
            user=user,
            attempted_username=username,
            method='PASSWORD',
            success=success,
            ip=ip,
            user_agent=ua
        )

        if not user:
            return Response({'detail': 'Invalid username or password.'}, status=status.HTTP_400_BAD_REQUEST)

        auth_login(request, user)
        redirect_url = '/admin-panel/' if user.role == Role.ADMIN else ('/supervisor/' if user.role == Role.SUPERVISOR else '/assistant/')
        return Response({
            'detail': 'Password authentication successful.',
            'role': user.role,
            'redirect_url': redirect_url
        })


class ApiV1LoginView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        from django.contrib.auth import authenticate
        username = request.data.get('username', '').strip()
        password = request.data.get('password', '').strip()

        if not username or not password:
            return Response({'detail': 'Username and password are required.'}, status=status.HTTP_400_BAD_REQUEST)

        user = authenticate(request, username=username, password=password)
        if not user:
            u_obj = User.objects.filter(email__iexact=username).first()
            if u_obj:
                user = authenticate(request, username=u_obj.username, password=password)

        if not user:
            return Response({'detail': 'Invalid credentials.'}, status=status.HTTP_401_UNAUTHORIZED)

        auth_login(request, user)
        token = base64.b64encode(f"{user.username}:{timezone.now().timestamp()}".encode()).decode()

        return Response({
            "token": token,
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "role": user.role,
                "isActive": user.is_active
            }
        })


class ApiV1LogoutView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        auth_logout(request)
        return Response({"message": "Logged out successfully"})


class ApiV1MeView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        u = request.user
        return Response({
            "user": {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "role": u.role,
                "isActive": u.is_active
            }
        })



class LogoutAPIView(APIView):
    def post(self, request):
        auth_logout(request)
        return Response({'detail': 'Logged out successfully.'})


class AdminUsersListAPIView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        paginator = PageNumberPagination()
        paginator.page_size = 25
        users = User.objects.all().order_by('-date_joined')
        page = paginator.paginate_queryset(users, request)
        serializer = UserListSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)


class AdminRegeneratePinAPIView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, user_id):
        user = User.objects.filter(id=user_id).first()
        if not user:
            return Response({'detail': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)

        try:
            new_pin = regenerate_user_pin(user)
            logger.info(f"Admin {request.user.username} regenerated backup PIN for {user.username}")
            return Response({
                'detail': f"New backup PIN generated for {user.username}. Make sure to record it immediately.",
                'plain_pin': new_pin,
                'username': user.username
            })
        except PinExhaustedError as e:
            return Response({'detail': str(e)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


class AdminLoginAuditAPIView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        paginator = PageNumberPagination()
        paginator.page_size = 25
        audits = LoginAudit.objects.all().order_by('-timestamp')
        page = paginator.paginate_queryset(audits, request)
        serializer = LoginAuditSerializer(page, many=True)
        return paginator.get_paginated_response(serializer.data)

