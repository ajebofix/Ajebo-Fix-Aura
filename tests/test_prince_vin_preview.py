from unittest.mock import Mock, patch

import requests

from intelligence.providers.nhtsa import NHTSAVINProvider


def response(row):
    result = Mock()
    result.json.return_value = {"Results":[row]}
    return result


def test_european_mercedes_fin_offline_no_wrong_year():
    p = NHTSAVINProvider()
    with patch("intelligence.providers.nhtsa.requests.get") as get:
        result = p.decode_preview("WDD2040482A123456")
        assert result.success and result.source == "mercedes_fin_catalog"
        assert result.data["model"] == "C-Class 204"
        assert result.data["trim"] == "C 200 CGI"
        assert "year" not in result.data and "vin" not in result.data
        assert not get.called
        result = p.decode_preview("WDC2049871A123456")
        assert result.data["model"] == "GLK-Class 204"
        assert not get.called


def test_pattern_preview_only_sends_nonspecific_vin_prefix():
    p = NHTSAVINProvider()
    vin = "5UXWX7C50BA003928"
    with patch("intelligence.providers.nhtsa.requests.get", return_value=response({
            "ErrorCode":"6", "Make":"BMW","Model":"X3","ModelYear":"2011",
            "Trim":"xDrive35i","BodyClass":"Sport Utility Vehicle [SUV]/Multipurpose Vehicle [MPV]"})) as get:
        result = p.decode_preview(vin)
        assert result.success and result.data["model"] == "X3" and result.data["year"] == "2011"
        assert get.call_args.args[0].endswith("5UXWX7C5*BA?format=json")
        assert "003928" not in get.call_args.args[0] and vin not in get.call_args.args[0]


def test_imported_vehicle_partial_result_never_invents_model_or_year():
    p = NHTSAVINProvider()
    with patch("intelligence.providers.nhtsa.requests.get", return_value=response({
            "ErrorCode":"6,8", "Make":"TOYOTA", "Model":"", "ModelYear":"2002"})):
        result = p.decode_preview("JTDBR32E720123456")
        assert result.success and result.data == {"make":"TOYOTA", "quality":"make_only"}


def test_wmi_fallback_does_not_guess_ambiguous_make_or_model():
    p = NHTSAVINProvider()
    with patch("intelligence.providers.nhtsa.requests.get", side_effect=[
        response({"ErrorCode":"6,7", "Make":""}), response({"Make":"HONDA"})]) as get:
        result = p.decode_preview("JHMAA1234BA123456")
        assert result.success and result.data == {"make":"HONDA","quality":"make_only"}
        assert get.call_args.args[0].endswith("/DecodeWMI/JHM?format=json")
    with patch("intelligence.providers.nhtsa.requests.get", side_effect=[
        response({"ErrorCode":"6,7", "Make":""}), response({"Make":"HONDA, ACURA"})]):
        result = p.decode_preview("JHMAA1234BA123456")
        assert not result.success and result.errors == ["no_data"]


def test_provider_unavailable_and_invalid_input_separate():
    p = NHTSAVINProvider()
    with patch("intelligence.providers.nhtsa.requests.get", side_effect=requests.Timeout("private url")) as get:
        assert not p.decode_preview("invalid").success and not get.called
        result = p.decode_preview("5UXWX7C50BA003928")
        assert not result.success and result.errors == ["provider_unavailable"]
        assert "private" not in str(result.errors)


def test_w221_s350_long_wheelbase_original_specs():
    with patch("intelligence.providers.nhtsa.requests.get") as get:
        result = NHTSAVINProvider().decode_preview("WDD2211561A123456")
        assert result.success and result.source == "mercedes_fin_catalog"
        assert result.data == {
            "make": "Mercedes-Benz", "quality": "catalog", "designation": "221.156",
            "model": "S-Class 221", "trim": "S 350", "engine": "M272.965",
            "fuel_type": "Petrol", "body_style": "Saloon (long wheelbase)",
            "transmission": "Automatic (7G-Tronic)",
        }
        assert not get.called


def test_pattern_transmission_is_provider_supplied_only():
    p = NHTSAVINProvider()
    row = {"ErrorCode": "6", "Make": "BMW", "Model": "X3", "TransmissionStyle": "Automatic"}
    with patch("intelligence.providers.nhtsa.requests.get", return_value=response(row)):
        assert p.decode_preview("5UXWX7C50BA123456").data["transmission"] == "Automatic"
    row["ErrorCode"] = "6,8"
    with patch("intelligence.providers.nhtsa.requests.get", return_value=response(row)):
        assert "transmission" not in p.decode_preview("5UXWX7C50BA123456").data
