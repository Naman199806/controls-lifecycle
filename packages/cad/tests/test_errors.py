import cad
from parser.core.errors import AppError


def test_error_codes_are_unique_and_typed():
    classes = [cad.CadError, cad.CadTemplateUnknown, cad.CadParamsInvalid, cad.CadBuildUnavailable, cad.CadBuildFailed,
               cad.CadModelUnsupported, cad.CadModelTooLarge, cad.CadModelTooComplex, cad.CadModelTimeout,
               cad.CadModelUnreadable]
    codes = [c.code for c in classes]
    assert len(set(codes)) == len(codes) and all(c.startswith("CAD_") for c in codes)
    assert all(issubclass(c, AppError) for c in classes)
