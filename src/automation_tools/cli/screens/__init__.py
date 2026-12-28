"""Every tool screen, and the map from menu label to screen.

The rest of the app imports screens only from here, so how they are spread
over the modules of this package stays an internal detail.
"""
from automation_tools.cli.screens.ai import (
    OcrScreen,
    ReadmeScreen,
    SummarizerScreen,
    TranscriberScreen,
    TranslatorScreen,
)
from automation_tools.cli.screens.base import (
    ConfirmModal,
    ExecutionScreen,
    PathPickerModal,
    PresetModal,
    ProviderFieldMixin,
    ToolScreen,
    tui_confirm,
)
from automation_tools.cli.screens.conversion import (
    ConverterScreen,
    ImageProcessorScreen,
    PdfConverterScreen,
    PdfToolkitScreen,
)
from automation_tools.cli.screens.files import (
    ArchiverScreen,
    CleanerScreen,
    DuplicatesScreen,
    LogAnalyzerScreen,
    OrganizerScreen,
    RenamerScreen,
    SimilarImagesScreen,
)
from automation_tools.cli.screens.security import (
    EnvManagerScreen,
    FileTypeScreen,
    FlacCheckScreen,
    IntegrityScreen,
    MetadataScreen,
    PasswordScreen,
    VaultScreen,
)
from automation_tools.cli.screens.web import (
    InstagramScreen,
    MonitorScreen,
    WebClipperScreen,
    YoutubeScreen,
)
from automation_tools.core.registry import TOOLS

_SCREEN_CLASSES: dict[str, type[ToolScreen]] = {
    cls.__name__: cls
    for cls in (
        RenamerScreen,
        OrganizerScreen,
        DuplicatesScreen,
        CleanerScreen,
        ArchiverScreen,
        LogAnalyzerScreen,
        ConverterScreen,
        ImageProcessorScreen,
        PdfConverterScreen,
        PdfToolkitScreen,
        SummarizerScreen,
        TranslatorScreen,
        ReadmeScreen,
        OcrScreen,
        TranscriberScreen,
        MonitorScreen,
        YoutubeScreen,
        InstagramScreen,
        WebClipperScreen,
        MetadataScreen,
        PasswordScreen,
        VaultScreen,
        IntegrityScreen,
        EnvManagerScreen,
        SimilarImagesScreen,
        FileTypeScreen,
        FlacCheckScreen,
    )
}

# ── Screen map: tool label → Screen class (derived from core.registry.TOOLS) ─
SCREEN_MAP: dict[str, type[ToolScreen]] = {
    spec.raw_label: _SCREEN_CLASSES[spec.screen_name]
    for spec in TOOLS
}

__all__ = [
    "SCREEN_MAP",
    "ToolScreen",
    "ProviderFieldMixin",
    "ExecutionScreen",
    "ConfirmModal",
    "PathPickerModal",
    "PresetModal",
    "tui_confirm",
    "ArchiverScreen",
    "CleanerScreen",
    "ConverterScreen",
    "DuplicatesScreen",
    "EnvManagerScreen",
    "FileTypeScreen",
    "FlacCheckScreen",
    "ImageProcessorScreen",
    "InstagramScreen",
    "IntegrityScreen",
    "LogAnalyzerScreen",
    "MetadataScreen",
    "MonitorScreen",
    "OcrScreen",
    "OrganizerScreen",
    "PasswordScreen",
    "PdfConverterScreen",
    "PdfToolkitScreen",
    "ReadmeScreen",
    "RenamerScreen",
    "SimilarImagesScreen",
    "SummarizerScreen",
    "TranscriberScreen",
    "TranslatorScreen",
    "VaultScreen",
    "WebClipperScreen",
    "YoutubeScreen",
]
