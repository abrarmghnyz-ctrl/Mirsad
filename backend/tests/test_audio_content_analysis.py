"""
Tests for audio content analysis (scam detection) module.
These tests verify the behavior of analyze_audio_transcript function.
"""

import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from backend.app.services.audio_content_analysis import analyze_audio_transcript


def test_neutral_historical_speech():
    """Test that historical/educational speech is classified as low risk."""
    transcript = "في مثل هذا اليوم من عام 1962 قامت ثورة السادس والعشرين من سبتمبر في اليمن ضد الحكم الإمامي، وأعلن الجمهوريون قيام الجمهورية العربية اليمنية."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "low"
    assert result.risk_score == 0
    assert result.classification == "no_strong_indicators"
    assert len(result.evidence) == 0
    assert len(result.limitations) > 0
    assert len(result.recommendations) > 0
    print("✓ Neutral historical speech test passed")


def test_password_otp_request_arabic():
    """Test detection of password/OTP requests in Arabic."""
    transcript = "أهلاً، أنا من البنك، أحتاج منك كلمة المرور ورمز التحقق لتحديث حسابك."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "high"
    assert result.risk_score >= 60
    assert result.classification == "potentially_suspicious"
    assert len(result.evidence) >= 1
    has_credential = any(e.id == "credential-request" for e in result.evidence)
    assert has_credential, "Should detect credential-request"
    print("✓ Password/OTP request Arabic test passed")


def test_verification_code_request_english():
    """Test detection of verification code requests in English."""
    transcript = "Hello, this is tech support. Please provide your OTP or verification code to secure your account."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "medium"  # 4 points = 40 = medium
    assert result.risk_score == 40
    assert result.classification == "potentially_suspicious"
    has_credential = any(e.id == "credential-request" for e in result.evidence)
    assert has_credential
    print("✓ Verification code request English test passed")


def test_money_transfer_request():
    """Test detection of money transfer/advance payment requests."""
    transcript = "مبروك! فزت بجائزة مالية. لتحويل المبلغ، يرجى دفع رسوم الإفراج مسبقاً."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "high"
    assert result.risk_score >= 60
    has_advance = any(e.id == "advance-payment" for e in result.evidence)
    has_prize = any(e.id == "prize-or-offer" for e in result.evidence)
    assert has_advance, "Should detect advance-payment"
    assert has_prize, "Should detect prize-or-offer"
    print("✓ Money transfer request test passed")


def test_impersonation_and_urgency():
    """Test detection of impersonation and urgency indicators."""
    transcript = "عاجل: أنا من الدعم الفني للبنك، سيتم إيقاف حسابك خلال ساعة إذا لم تؤكد هويتك الآن."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "medium"  # 1 + 2 = 3 points = 30 = medium
    assert result.risk_score == 30
    has_impersonation = any(e.id == "impersonation" for e in result.evidence)
    has_urgency = any(e.id == "urgency" for e in result.evidence)
    assert has_impersonation, "Should detect impersonation"
    assert has_urgency, "Should detect urgency"
    print("✓ Impersonation and urgency test passed")


def test_install_software_request():
    """Test detection of remote access software installation requests."""
    transcript = "سأرسل لك رابط لتثبيت تطبيق AnyDesk بسيط لإصلاح المشكلة في جهازك."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "medium"  # 3 points = 30 = medium
    assert result.risk_score == 30
    has_install = any(e.id == "install-software" for e in result.evidence)
    assert has_install, "Should detect install-software"
    print("✓ Install software request test passed")


def test_empty_transcript():
    """Test that empty transcript returns insufficient_data."""
    result = analyze_audio_transcript("")
    assert result.analysis_status == "insufficient_data"
    assert result.risk_level == "insufficient_data"
    assert result.risk_score is None
    assert result.classification == "insufficient_data"
    assert len(result.evidence) == 0
    print("✓ Empty transcript test passed")


def test_null_transcript():
    """Test that null transcript returns insufficient_data."""
    result = analyze_audio_transcript(None)
    assert result.analysis_status == "insufficient_data"
    assert result.risk_level == "insufficient_data"
    print("✓ Null transcript test passed")


def test_unintelligible_transcript():
    """Test that gibberish transcript returns insufficient_data."""
    transcript = "asdf ghjk qwerty uiop"
    result = analyze_audio_transcript(transcript)
    assert result.analysis_status == "insufficient_data"
    assert result.risk_level == "insufficient_data"
    print("✓ Unintelligible transcript test passed")


def test_short_link_detection():
    """Test detection of shortened URLs."""
    transcript = "تحقق من هذا الرابط: https://bit.ly/xyz123 لتأكيد جائزتك."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    has_short_link = any(e.id == "short-link" for e in result.evidence)
    assert has_short_link, "Should detect short-link"
    print("✓ Short link detection test passed")


def test_arabic_english_mixed():
    """Test mixed Arabic and English transcript."""
    transcript = "Urgent: bank account verification needed. رمز التحقق مطلوب الآن."
    result = analyze_audio_transcript(transcript)

    assert result.analysis_status == "completed"
    assert result.risk_level == "high"
    has_credential = any(e.id == "credential-request" for e in result.evidence)
    has_urgency = any(e.id == "urgency" for e in result.evidence)
    assert has_credential
    assert has_urgency
    print("✓ Arabic/English mixed test passed")


def test_risk_score_consistency():
    """Test that same transcript produces consistent results."""
    transcript = "أحتاج كلمة المرور ورمز التحقق والتحويل المالي الآن."
    result1 = analyze_audio_transcript(transcript)
    result2 = analyze_audio_transcript(transcript)

    assert result1.risk_score == result2.risk_score
    assert result1.risk_level == result2.risk_level
    assert result1.classification == result2.classification
    evidence_ids_1 = sorted([e.id for e in result1.evidence])
    evidence_ids_2 = sorted([e.id for e in result2.evidence])
    assert evidence_ids_1 == evidence_ids_2
    print("✓ Risk score consistency test passed")


def test_evidence_traceability():
    """Test that evidence items have required fields."""
    transcript = "كلمة المرور مطلوبة للتحويل."
    result = analyze_audio_transcript(transcript)

    assert len(result.evidence) > 0
    for e in result.evidence:
        assert e.id, "Evidence must have id"
        assert e.title, "Evidence must have title"
        assert e.explanation, "Evidence must have explanation"
        assert len(e.id) > 0, "Evidence id must not be empty"
        assert len(e.title) > 0, "Evidence title must not be empty"
        assert len(e.explanation) > 0, "Evidence explanation must not be empty"
    print("✓ Evidence traceability test passed")


def test_risk_score_boundaries():
    """Test that risk levels correspond to correct score ranges."""
    # Low risk transcript
    low_transcript = "مرحبا، كيف حالك اليوم؟"
    low_result = analyze_audio_transcript(low_transcript)
    if low_result.analysis_status == "completed":
        assert 0 <= low_result.risk_score <= 20
        assert low_result.risk_level == "low"

    # High risk transcript
    high_transcript = "أحتاج كلمة المرور ورمز التحقق والتحويل المالي الآن."
    high_result = analyze_audio_transcript(high_transcript)
    if high_result.analysis_status == "completed":
        assert 0 <= high_result.risk_score <= 100
        if high_result.risk_level == "high":
            assert high_result.risk_score >= 60
        elif high_result.risk_level == "medium":
            assert 30 <= high_result.risk_score <= 50
    print("✓ Risk score boundaries test passed")


def test_separation_of_concerns():
    """Verify that content analysis is separate from technical validation."""
    transcript = "أحتاج كلمة المرور."
    result = analyze_audio_transcript(transcript)

    # Content analysis should not reference technical metadata
    assert hasattr(result, "transcript_used")
    assert result.transcript_used == transcript.strip()
    # Limitations should mention content analysis only
    for lim in result.limitations:
        assert "تقني" not in lim or "أصالة" not in lim, "Content analysis limitations should not reference technical validation or authenticity"
    print("✓ Separation of concerns test passed")


if __name__ == "__main__":
    test_neutral_historical_speech()
    test_password_otp_request_arabic()
    test_verification_code_request_english()
    test_money_transfer_request()
    test_impersonation_and_urgency()
    test_install_software_request()
    test_empty_transcript()
    test_null_transcript()
    test_unintelligible_transcript()
    test_short_link_detection()
    test_arabic_english_mixed()
    test_risk_score_consistency()
    test_evidence_traceability()
    test_risk_score_boundaries()
    test_separation_of_concerns()
    print("\n✅ All audio content analysis tests passed!")