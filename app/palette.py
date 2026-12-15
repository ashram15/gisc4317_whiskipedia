from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QApplication, QComboBox, QStyle, QStyleOptionComboBox

# Whiskipedia dark charcoal and orange design tokens
BG_ROOT = "#242424"
BG_SIDEBAR = "#242424"
BG_CARD = "#383838"
BG_CARD_2 = "#2E2E2E"
BG_INPUT = "#383838"
BG_HOVER = "#444444"
BG_PRESSED = "#4E4E4E"
BG_DISABLED = "#2C2C2C"

BORDER = "#555555"
BORDER_SUBTLE = "#3E3E3E"
BORDER_INPUT = "#555555"
GRID_LINE = "#4A4A4A"

TEXT = "#F3F0ED"
TEXT_MUTED = "#B5B1AD"
TEXT_FAINT = "#8E8A86"

ACCENT = "#E8793F"
ACCENT_BRIGHT = "#F18B50"
ACCENT_DEEP = "#C9632E"
ON_ACCENT = "#242424"

GOOD = "#6FBF73"
BAD = "#E05A47"

STAR_EMPTY = "#66625E"


# Builds a dark Fusion QPalette matching the QSS tokens
def qt_palette() -> QPalette:
    pal = QPalette()

    window = QColor(BG_ROOT)
    base = QColor(BG_INPUT)
    alt_base = QColor(BG_CARD_2)
    button = QColor(BG_CARD)
    text = QColor(TEXT)
    muted = QColor(TEXT_MUTED)
    faint = QColor(TEXT_FAINT)
    accent = QColor(ACCENT)
    accent_bright = QColor(ACCENT_BRIGHT)
    on_accent = QColor(ON_ACCENT)
    border = QColor(BORDER)

    for group in (QPalette.Active, QPalette.Inactive):
        pal.setColor(group, QPalette.Window, window)
        pal.setColor(group, QPalette.WindowText, text)
        pal.setColor(group, QPalette.Base, base)
        pal.setColor(group, QPalette.AlternateBase, alt_base)
        pal.setColor(group, QPalette.ToolTipBase, button)
        pal.setColor(group, QPalette.ToolTipText, text)
        pal.setColor(group, QPalette.Text, text)
        pal.setColor(group, QPalette.PlaceholderText, faint)
        pal.setColor(group, QPalette.Button, button)
        pal.setColor(group, QPalette.ButtonText, text)
        pal.setColor(group, QPalette.BrightText, text)
        pal.setColor(group, QPalette.Link, accent)
        pal.setColor(group, QPalette.LinkVisited, accent_bright)
        pal.setColor(group, QPalette.Highlight, accent)
        pal.setColor(group, QPalette.HighlightedText, on_accent)
        pal.setColor(group, QPalette.Light, QColor(BG_HOVER))
        pal.setColor(group, QPalette.Midlight, button)
        pal.setColor(group, QPalette.Mid, border)
        pal.setColor(group, QPalette.Dark, QColor(BG_CARD_2))
        pal.setColor(group, QPalette.Shadow, QColor("#181818"))

    pal.setColor(QPalette.Disabled, QPalette.Window, window)
    pal.setColor(QPalette.Disabled, QPalette.WindowText, faint)
    pal.setColor(QPalette.Disabled, QPalette.Base, QColor(BG_DISABLED))
    pal.setColor(QPalette.Disabled, QPalette.AlternateBase, alt_base)
    pal.setColor(QPalette.Disabled, QPalette.Text, faint)
    pal.setColor(QPalette.Disabled, QPalette.PlaceholderText, QColor("#66625E"))
    pal.setColor(QPalette.Disabled, QPalette.Button, QColor(BG_DISABLED))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, faint)
    pal.setColor(QPalette.Disabled, QPalette.Highlight, QColor(BG_HOVER))
    pal.setColor(QPalette.Disabled, QPalette.HighlightedText, muted)
    return pal


# Paints a crisp dropdown chevron on every styled QComboBox without external icon files
class _ComboChevronFilter(QObject):
    # Tracks widgets mid paint to prevent recursive event delivery
    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._painting: set[int] = set()

    # Lets QComboBox paint normally, then draws the chevron inside its arrow rect
    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if (event.type() == QEvent.Paint and isinstance(obj, QComboBox)
                and id(obj) not in self._painting):
            self._painting.add(id(obj))
            try:
                QApplication.sendEvent(obj, event)
                opt = QStyleOptionComboBox()
                obj.initStyleOption(opt)
                rect = obj.style().subControlRect(
                    QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxArrow, obj)
                cx = rect.center().x() if rect.isValid() and rect.width() > 0 else obj.width() - 14
                cy = rect.center().y() if rect.isValid() and rect.height() > 0 else obj.height() // 2
                color = QColor(TEXT_MUTED if obj.isEnabled() else TEXT_FAINT)
                painter = QPainter(obj)
                painter.setRenderHint(QPainter.Antialiasing)
                path = QPainterPath()
                path.moveTo(cx - 4.0, cy - 2.0)
                path.lineTo(cx, cy + 2.0)
                path.lineTo(cx + 4.0, cy - 2.0)
                painter.setPen(QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                painter.setBrush(Qt.NoBrush)
                painter.drawPath(path)
                painter.end()
                return True
            finally:
                self._painting.discard(id(obj))
        return False


# Applies the dark QPalette, stylesheet, and combobox chevron painter to the application
def apply_theme(app) -> None:
    app.setPalette(qt_palette())
    app.setStyleSheet(qss())
    if getattr(app, "_chevron_filter", None) is None:
        flt = _ComboChevronFilter(app)
        app.installEventFilter(flt)
        app._chevron_filter = flt


# Returns the complete application QSS stylesheet
def qss() -> str:
    return f"""
* {{
    font-family: "Segoe UI", "Noto Sans", sans-serif;
    selection-background-color: {ACCENT};
    selection-color: {ON_ACCENT};
}}

QMainWindow, QDialog {{ background: {BG_ROOT}; color: {TEXT}; }}
QWidget#centralwidget {{ background: {BG_ROOT}; }}
QToolTip {{
    background: {BG_CARD};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px 8px;
}}

/* ---------------- sidebar ---------------- */
QFrame#Sidebar {{
    background: {BG_SIDEBAR};
    border: none;
}}
QLabel#LogoLabel {{
    color: {TEXT}; font-size: 22px; font-weight: 700; letter-spacing: 0.5px;
}}
QListWidget#NavList {{
    background: transparent; border: none; outline: 0;
    color: {TEXT_MUTED}; font-size: 13px;
}}
QListWidget#NavList::item {{
    padding: 11px 14px;
    border-radius: 6px;
}}
QListWidget#NavList::item:hover {{ background: {BG_CARD}; color: {TEXT}; }}
QListWidget#NavList::item:selected {{
    background: {ACCENT}; color: {ON_ACCENT}; font-weight: 600;
}}
QFrame#VLine {{ color: {BORDER_SUBTLE}; background: {BORDER_SUBTLE}; border: none; }}

/* ---------------- generic typography ---------------- */
QLabel#LibraryTitle, QLabel#RecipeTitleLabel, QLabel#ImportTitle,
QLabel#EditorTitle, QLabel#MapTitle {{
    color: {TEXT}; font-size: 24px; font-weight: 600;
}}
QLabel#VerifyHeading {{ color: {TEXT}; font-size: 15px; font-weight: 600; }}
QLabel#FoldersHeading, QLabel#DetailsHeading, QLabel#IngredientsHeading,
QLabel#StoresHeading, QLabel#ScaleHeading, QLabel#IngredientResultsHeading {{
    color: {TEXT}; font-size: 12px; font-weight: 600;
}}
QLabel#Muted, QLabel#RecipeMetaLabel, QLabel#ScaleHintLabel,
QLabel#PipelineStatusLabel, QLabel#ManualHintLabel,
QLabel#ProvenanceLabel, QLabel#EditorStatusLabel,
QLabel#MapLegendLabel, QLabel#StoreHintLabel, QLabel#RatingCaption,
QLabel#IngredientsHint, QLabel#StepsHint, QLabel#VerifyHeadingNote,
QLabel#SearchSummary {{
    color: {TEXT_MUTED}; font-size: 11px;
}}
QLabel#EmptyStateLabel {{ color: {TEXT_FAINT}; font-size: 12px; }}
QLabel {{
    /* default label ink (specific #id rules override) */
    color: {TEXT};
}}

/* ---------------- cards ---------------- */
QFrame#Card, QFrame#FolderPanel, QFrame#PipelineCard, QFrame#VerifyCard,
QFrame#MapCard, QFrame#StorePanel {{
    background: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QFrame#SelectedStoreCard {{
    background: {BG_CARD_2};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#SelectedStoreName {{
    color: {TEXT}; font-size: 13px; font-weight: 700;
}}
QLabel#SelectedStoreMeta {{
    color: {ACCENT}; font-size: 11px; font-weight: 600;
}}
QLabel#SelectedStoreAddress {{
    color: {TEXT_MUTED}; font-size: 11px;
}}
QLabel#StoreCountBadge {{
    color: {ACCENT}; font-size: 11px; font-weight: 700;
}}
QPushButton#CopyAddressButton, QPushButton#DirectionsButton,
QPushButton#StoreInfoButton, QPushButton#LoadMoreButton {{
    padding: 5px 10px; font-size: 11px;
}}

/* ---------------- nutrition table grid ---------------- */
QFrame#NutritionGrid {{
    background: {BG_CARD_2};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#NutritionHeadCalories, QLabel#NutritionHeadProtein,
QLabel#NutritionHeadCarbs, QLabel#NutritionHeadFat,
QLabel#NutritionHeadFiber, QLabel#NutritionHeadSugar,
QLabel#NutritionHeadCholesterol, QLabel#NutritionHeadSodium {{
    color: {TEXT_MUTED}; font-size: 10px; font-weight: 600;
    background: {BG_ROOT};
    border-bottom: 1px solid {BORDER};
    border-right: 1px solid {BORDER};
    padding: 8px 4px;
}}
/* second row of the grid starts under a divider */
QLabel#NutritionHeadFiber, QLabel#NutritionHeadSugar,
QLabel#NutritionHeadCholesterol, QLabel#NutritionHeadSodium {{
    border-top: 1px solid {BORDER};
}}
QLabel#NutritionHeadFat, QLabel#NutritionHeadSodium {{ border-right: none; }}
QLabel#CaloriesValue, QLabel#ProteinValue, QLabel#CarbsValue,
QLabel#FatValue, QLabel#FiberValue, QLabel#SugarValue,
QLabel#CholesterolValue, QLabel#SodiumValue {{
    color: {TEXT}; font-size: 19px; font-weight: 600;
    background: {BG_CARD_2};
    border-right: 1px solid {BORDER};
    padding-top: 14px; padding-bottom: 15px;
}}
QLabel#FatValue, QLabel#SodiumValue {{ border-right: none; }}

/* disclaimer under the nutrition grid */
QLabel#NutritionNoteLabel {{
    color: {TEXT_MUTED}; font-size: 13px; font-weight: 600;
}}
QLabel#ErrorBanner, QLabel#ImportErrorLabel {{
    background: #3B2624; color: {TEXT};
    border: 1px solid {BAD}; border-radius: 6px; padding: 8px 12px;
}}

/* ---------------- inputs ---------------- */
QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
    background: {BG_INPUT};
    border: 1px solid {BORDER_INPUT};
    border-radius: 6px;
    padding: 7px 10px;
    color: {TEXT};
    font-size: 12px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {ACCENT};
}}
QLineEdit[readOnly="true"] {{ color: {TEXT_MUTED}; }}
QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    border: none;
    width: 24px;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    border: none; width: 20px;
}}
QComboBox QAbstractItemView {{
    background: {BG_CARD}; color: {TEXT};
    border: 1px solid {BORDER_INPUT}; selection-background-color: {ACCENT};
    selection-color: {ON_ACCENT};
}}
QCheckBox {{ color: {TEXT_MUTED}; font-size: 12px; spacing: 7px; }}
QCheckBox::indicator {{
    width: 16px; height: 16px;
    border: 1px solid {BORDER_INPUT}; border-radius: 3px; background: {BG_INPUT};
}}
QCheckBox::indicator:hover {{ border: 1px solid {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT}; }}

/* ---------------- buttons ---------------- */
QPushButton {{
    background: {BG_CARD}; color: {TEXT};
    border: 1px solid {BORDER_INPUT}; border-radius: 6px;
    padding: 8px 16px; font-size: 12px; font-weight: 600;
}}
QPushButton:hover {{ background: {BG_HOVER}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: {BG_PRESSED}; }}
QPushButton:disabled {{
    color: {TEXT_FAINT}; background: {BG_DISABLED}; border-color: {BORDER_SUBTLE};
}}
QPushButton#NewFolderButton, QPushButton#RenameFolderButton,
QPushButton#DeleteFolderButton, QPushButton#MapHomeButton {{
    padding: 6px 6px; font-size: 11px;
}}
QPushButton#Primary, QPushButton#NewRecipeButton, QPushButton#FetchButton,
QPushButton#EditRecipeButton, QPushButton#ConfirmImportButton,
QPushButton#SaveRecipeButton, QPushButton#ApplyFiltersButton,
QPushButton#CookModeButton, QPushButton#SetZipButton,
QPushButton#FiltersButton, QPushButton#NewFolderButton,
QPushButton#RenameFolderButton, QPushButton#DeleteFolderButton,
QPushButton#AddIngredientButton, QPushButton#ShoppingListButton {{
    background: {ACCENT}; color: {ON_ACCENT};
    border: 1px solid {ACCENT}; font-weight: 700;
}}
QPushButton#Primary:hover, QPushButton#NewRecipeButton:hover,
QPushButton#FetchButton:hover, QPushButton#EditRecipeButton:hover,
QPushButton#ConfirmImportButton:hover, QPushButton#SaveRecipeButton:hover,
QPushButton#ApplyFiltersButton:hover, QPushButton#CookModeButton:hover,
QPushButton#SetZipButton:hover, QPushButton#FiltersButton:hover,
QPushButton#NewFolderButton:hover, QPushButton#RenameFolderButton:hover,
QPushButton#DeleteFolderButton:hover, QPushButton#AddIngredientButton:hover,
QPushButton#ShoppingListButton:hover {{
    background: {ACCENT_BRIGHT}; border-color: {ACCENT_BRIGHT};
}}
QPushButton#Primary:pressed, QPushButton#NewRecipeButton:pressed,
QPushButton#FetchButton:pressed, QPushButton#EditRecipeButton:pressed,
QPushButton#ConfirmImportButton:pressed, QPushButton#SaveRecipeButton:pressed,
QPushButton#ApplyFiltersButton:pressed, QPushButton#CookModeButton:pressed,
QPushButton#SetZipButton:pressed, QPushButton#FiltersButton:pressed,
QPushButton#NewFolderButton:pressed, QPushButton#RenameFolderButton:pressed,
QPushButton#DeleteFolderButton:pressed, QPushButton#AddIngredientButton:pressed,
QPushButton#ShoppingListButton:pressed {{
    background: {ACCENT_DEEP}; border-color: {ACCENT_DEEP};
}}
QPushButton#Primary:disabled, QPushButton#NewRecipeButton:disabled,
QPushButton#FetchButton:disabled, QPushButton#EditRecipeButton:disabled,
QPushButton#ConfirmImportButton:disabled, QPushButton#SaveRecipeButton:disabled,
QPushButton#ApplyFiltersButton:disabled, QPushButton#CookModeButton:disabled,
QPushButton#SetZipButton:disabled, QPushButton#FiltersButton:disabled,
QPushButton#NewFolderButton:disabled, QPushButton#RenameFolderButton:disabled,
QPushButton#DeleteFolderButton:disabled, QPushButton#AddIngredientButton:disabled,
QPushButton#ShoppingListButton:disabled {{
    background: {BG_DISABLED}; color: {TEXT_FAINT}; border-color: {BORDER_SUBTLE};
}}
QPushButton#ClearFiltersButton {{ padding: 6px 10px; font-size: 11px; }}
QPushButton#RemoveIngredientButton {{
    padding: 4px 0px; font-size: 14px; font-weight: 700;
    color: {TEXT_MUTED};
}}
QPushButton#RemoveIngredientButton:hover {{
    color: {TEXT}; border-color: {BAD}; background: #3B2624;
}}
QPushButton#DeleteRecipeButton {{
    background: #3B2624; color: {TEXT};
    border: 1px solid {BAD}; font-weight: 700;
}}
QPushButton#DeleteRecipeButton:hover {{
    background: #52302D; border-color: {BAD};
}}
QPushButton#DeleteRecipeButton:pressed {{
    background: #2E1D1B; border-color: {BAD};
}}
QLabel#IngredientColQty, QLabel#IngredientColUnit, QLabel#IngredientColItem {{
    color: {TEXT_MUTED}; font-size: 11px; font-weight: 600;
}}
QWidget#IngredientRowsHost {{ background: transparent; }}

/* ---------------- filters popup ---------------- */
QLabel#FilterSummaryLabel, QLabel#FilterHintLabel, QLabel#FilterRowDash {{
    color: {TEXT_MUTED}; font-size: 12px;
}}
QLabel#FilterSectionTime, QLabel#FilterSectionSize,
QLabel#FilterSectionIngredients, QLabel#FilterSectionNutrition {{
    color: {ACCENT}; font-size: 10px; font-weight: 700;
    padding-top: 6px; border-bottom: 1px solid {BORDER}; padding-bottom: 4px;
}}
QWidget#FilterScrollBody {{ background: transparent; }}
QLineEdit#RangeValue {{ padding: 4px 2px; }}
QLineEdit#RangeValue[invalid="true"] {{ border: 2px solid {BAD}; font-weight: 600; }}

/* ---------------- lists / tables / tabs ---------------- */
QListWidget {{
    background: transparent; border: none; outline: 0;
    color: {TEXT}; font-size: 12px;
}}
QListWidget::item {{ padding: 7px 10px; border-radius: 4px; }}
QListWidget::item:hover {{ background: {BG_HOVER}; }}
QListWidget::item:selected {{ background: {ACCENT}; color: {ON_ACCENT}; font-weight: 600; }}
QFrame#StepsFrame {{
    background: {BG_CARD};
    border: 1px solid {BORDER};
    border-radius: 6px;
}}
QLabel#StepsTableHeader {{
    color: {TEXT_MUTED}; font-size: 10px; font-weight: 600;
    background: {BG_CARD_2};
    border-bottom: 1px solid {BORDER};
    padding: 8px 10px;
}}
QListWidget#StepList {{
    background: {BG_CARD};
    alternate-background-color: {BG_CARD_2};
    border: none;
    color: {TEXT};
    font-size: 12px;
}}
QListWidget#StepList::item {{
    padding: 5px 10px;
    border-radius: 0px;
}}
QListWidget#StepList::item:hover {{ background: {BG_HOVER}; }}
QListWidget#StepList::item:selected {{ background: {ACCENT}; color: {ON_ACCENT}; font-weight: 600; }}

QScrollArea {{ background: transparent; border: none; }}
QWidget#CardGridHost {{ background: transparent; }}

QTableWidget {{
    background: {BG_CARD}; alternate-background-color: {BG_CARD_2};
    border: none;
    gridline-color: {GRID_LINE}; color: {TEXT}; font-size: 12px;
}}
QTableWidget::item {{ padding: 6px; }}
QTableWidget::item:selected {{ background: {ACCENT}; color: {ON_ACCENT}; }}
QHeaderView::section {{
    background: {BG_CARD_2}; color: {TEXT_MUTED};
    border: none; padding: 8px 6px; font-weight: 600;
}}
QHeaderView {{ background: {BG_CARD_2}; }}
QTableCornerButton::section {{
    background: {BG_CARD_2}; border: none;
}}

QTabWidget::pane {{
    background: {BG_CARD}; border: 1px solid {BORDER};
    border-radius: 6px;
    top: -1px;
}}
QTabBar::tab {{
    background: transparent; color: {TEXT_MUTED};
    padding: 9px 18px; font-size: 12px;
}}
QTabBar::tab:selected {{
    background: {BG_CARD}; color: {ACCENT}; font-weight: 600;
    border: 1px solid {BORDER}; border-bottom: 1px solid {BG_CARD};
    border-top-left-radius: 6px; border-top-right-radius: 6px;
}}
QTabBar::tab:hover:!selected {{ color: {TEXT}; }}

/* ---------------- scrollbars / progress ---------------- */
QScrollBar:vertical, QScrollBar:horizontal {{
    background: transparent; width: 10px; height: 10px; margin: 2px;
}}
QScrollBar::handle {{
    background: {BORDER_INPUT}; border-radius: 4px; min-height: 30px;
}}
QScrollBar::handle:hover {{ background: #737373; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QProgressBar {{
    background: {BG_CARD_2}; border: 1px solid {BORDER}; border-radius: 3px;
    min-height: 6px; max-height: 6px;
}}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}

/* ---------------- custom widgets (promoted) ---------------- */
RecipeCard {{
    background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 6px;
}}
RecipeCard:hover {{ border: 1px solid {ACCENT}; }}
QLabel#CardTitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
QLabel#CardMeta {{ color: {TEXT_MUTED}; font-size: 10px; }}
QPushButton#CardFavButton {{
    background: transparent; border: none; padding: 0;
    color: {TEXT_FAINT}; font-size: 18px;
}}
QPushButton#CardFavButton:hover {{
    background: transparent; border: none; color: {ACCENT_BRIGHT};
}}
QPushButton#CardFavButton:checked {{ color: {ACCENT}; }}
QPushButton#CardFavButton:checked:hover {{ color: {ACCENT_BRIGHT}; }}

QPushButton#ScaleMinus, QPushButton#ScalePlus,
QPushButton#RangeMinus, QPushButton#RangePlus {{
    padding: 2px; font-size: 16px; font-weight: 600;
    min-width: 30px;
}}
QLabel#ScaleValueLabel {{ color: {TEXT}; font-size: 17px; font-weight: 600; }}

QStatusBar {{ background: {BG_SIDEBAR}; color: {TEXT_MUTED}; }}
QStatusBar::item {{ border: none; }}

CookModeDialog {{ background: {BG_ROOT}; }}
QFrame#CookNutritionBar {{
    background: {BG_CARD_2}; border: 1px solid {BORDER}; border-radius: 6px;
}}
QLabel#CookNutritionHeading {{
    color: {ACCENT}; font-size: 11px; font-weight: 700;
}}
QLabel#CookNutritionLabel {{
    color: {TEXT}; font-size: 12px; font-weight: 600;
}}
QFrame#CookIngredientsCard, QFrame#CookStepsCard {{
    background: {BG_CARD}; border: 1px solid {BORDER}; border-radius: 6px;
}}
QLabel#CookTitleLabel {{ color: {TEXT}; font-size: 20px; font-weight: 600; }}
QLabel#CookServingsLabel {{ color: {ACCENT}; font-size: 13px; font-weight: 700; }}
QLabel#CookHintLabel {{ color: {TEXT_MUTED}; font-size: 12px; }}
QLabel#CookIngredientsHeading, QLabel#CookStepsHeading {{
    color: {ACCENT}; font-size: 18px; font-weight: 700;
}}
QTextBrowser#CookIngredientsView, QTextBrowser#CookStepsView {{
    background: transparent; border: none;
    color: {TEXT}; font-size: 42px;
}}
"""
