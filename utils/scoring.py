"""
Temperature scoring and portfolio aggregation utilities.
Handles calculation of temperature scores at company and portfolio level.
"""
import pandas as pd
from typing import List, Optional

from ITR.temperature_score import TemperatureScore, Scenario, ScenarioType, EngagementType
from ITR.configs import TemperatureScoreConfig
from ITR.portfolio_aggregation import PortfolioAggregationMethod
from ITR.portfolio_coverage_tvp import PortfolioCoverageTVP
from ITR.interfaces import ETimeFrames, EScope
from ITR.data.excel import ExcelProvider

from utils.cta import local_cta_config, temperature_cta_context, validate_cta


# Mapping for UI display names
TIMEFRAME_OPTIONS = {
    "SHORT": ETimeFrames.SHORT,
    "MID": ETimeFrames.MID,
    "LONG": ETimeFrames.LONG,
}

SCOPE_OPTIONS = {
    "Scope 1": EScope.S1,
    "Scope 2": EScope.S2,
    "Scope 3": EScope.S3,
    "Scope 1+2": EScope.S1S2,
    "Scope 1+2+3": EScope.S1S2S3,
}

AGGREGATION_OPTIONS = {
    "WATS (Weighted Average)": PortfolioAggregationMethod.WATS,
    "TETS (Total Emissions)": PortfolioAggregationMethod.TETS,
    "MOTS (Market Owned)": PortfolioAggregationMethod.MOTS,
    "EOTS (Enterprise Owned)": PortfolioAggregationMethod.EOTS,
    "ECOTS (EV + Cash Owned)": PortfolioAggregationMethod.ECOTS,
    "AOTS (Assets Owned)": PortfolioAggregationMethod.AOTS,
    "ROTS (Revenue Owned)": PortfolioAggregationMethod.ROTS,
}


def get_timeframe_options() -> dict:
    """Return timeframe options for UI dropdowns."""
    return TIMEFRAME_OPTIONS


def get_scope_options() -> dict:
    """Return scope options for UI dropdowns."""
    return SCOPE_OPTIONS


def get_aggregation_options() -> dict:
    """Return aggregation method options for UI dropdowns."""
    return AGGREGATION_OPTIONS


def calculate_temperature_scores(
    _provider: ExcelProvider,
    _companies: list,
    time_frames: List[ETimeFrames],
    scopes: List[EScope],
    aggregation_method: PortfolioAggregationMethod,
    grouping: Optional[List[str]] = None,
    sbti_factor: float = 1.0,
    cta_file_path: Optional[str] = None,
    data_hash: Optional[str] = None,
    cta_hash: Optional[str] = None,
) -> pd.DataFrame:
    """
    Calculate temperature scores for all companies in portfolio.
    
    Args:
        _provider: ExcelProvider with fundamental/target data
        _companies: List of PortfolioCompany objects
        time_frames: List of timeframes to calculate
        scopes: List of scopes to calculate
        aggregation_method: Method for aggregating scores
        grouping: Optional list of columns to group by
        
    Returns:
        DataFrame with amended portfolio including temperature scores
    """
    # Ensure all prerequisite scopes are present so the ITR library's
    # _prepare_data / _calculate_s1s2_score don't fail when only a
    # partial set (e.g. S1 + S1S2 without S2) is requested.
    _scopes = list(scopes)
    if EScope.S1S2 in _scopes:
        if EScope.S1 not in _scopes:
            _scopes.append(EScope.S1)
        if EScope.S2 not in _scopes:
            _scopes.append(EScope.S2)
    if EScope.S1S2S3 in _scopes:
        if EScope.S1S2 not in _scopes:
            _scopes.append(EScope.S1S2)
        if EScope.S3 not in _scopes:
            _scopes.append(EScope.S3)
        # S1S2 was just added, so also ensure S1/S2
        if EScope.S1 not in _scopes:
            _scopes.append(EScope.S1)
        if EScope.S2 not in _scopes:
            _scopes.append(EScope.S2)

    class ScoreConfig(TemperatureScoreConfig):
        SBTI_FACTOR = sbti_factor

    ts_kwargs = dict(
        time_frames=time_frames,
        scopes=_scopes,
        aggregation_method=aggregation_method,
        grouping=grouping,
        config=ScoreConfig,
    )
    if sbti_factor != 1.0 and cta_file_path is not None:
        ts_kwargs["cta_file_path"] = cta_file_path

    temperature_score = TemperatureScore(**ts_kwargs)
    
    with temperature_cta_context(cta_file_path):
        amended_portfolio = temperature_score.calculate(
            data_providers=[_provider],
            portfolio=_companies
        )
    
    return amended_portfolio


def aggregate_portfolio_scores(
    amended_portfolio: pd.DataFrame,
    time_frames: List[ETimeFrames],
    scopes: List[EScope],
    aggregation_method: PortfolioAggregationMethod,
    grouping: Optional[List[str]] = None,
    sbti_factor: float = 1.0,
):
    """
    Aggregate company scores to portfolio level.
    
    Args:
        amended_portfolio: DataFrame with company temperature scores
        time_frames: List of timeframes
        scopes: List of scopes
        aggregation_method: Method for aggregating scores
        grouping: Optional grouping columns
        
    Returns:
        ScoreAggregation object with portfolio scores
    """
    class ScoreConfig(TemperatureScoreConfig):
        SBTI_FACTOR = sbti_factor

    temperature_score = TemperatureScore(
        time_frames=time_frames,
        scopes=scopes,
        aggregation_method=aggregation_method,
        grouping=grouping,
        config=ScoreConfig,
    )
    
    return temperature_score.aggregate_scores(amended_portfolio)

def grouped_temperature_scores(
    df: pd.DataFrame,
    time_frame: ETimeFrames,
    scope: EScope,
    aggregation_method: PortfolioAggregationMethod,
    grouping: List[str],
) -> pd.DataFrame:
    """Grouped temperature scores using the selected aggregation method (calculated by wwf-itr).

    Returns one row per group with the grouping columns + 'score'.
    Raises ValueError if the method's required data is missing.
    """
    ts = TemperatureScore(time_frames=[time_frame], scopes=[scope],
                          aggregation_method=aggregation_method, grouping=grouping)
    result = ts.aggregate_scores(df.copy())[time_frame.value][scope.name]
    if result is None:
        return pd.DataFrame(columns=grouping + ["score"])
    rows = [{**dict(zip(grouping, key.split("|||"))), "score": agg.score}
            for key, agg in result.grouped.items()]
    return pd.DataFrame(rows)


def get_aggregated_scores_df(aggregated_scores) -> pd.DataFrame:
    """
    Convert ScoreAggregation object to readable DataFrame.
    
    Args:
        aggregated_scores: ScoreAggregation object
        
    Returns:
        DataFrame with scores by timeframe/scope
    """
    df_agg = pd.DataFrame(aggregated_scores.dict()).apply(
        lambda x: x.map(
            lambda y: round(y['all']['score'], 2)
            if y is not None and y['all'] is not None and 'score' in y['all']
            else None
        )
    )
    return df_agg


def calculate_portfolio_coverage(
    amended_portfolio: pd.DataFrame,
    aggregation_method: PortfolioAggregationMethod,
    cta_file_path: Optional[str] = None,
) -> float:
    """
    Calculate portfolio coverage (% with SBTi targets).
    
    Args:
        amended_portfolio: DataFrame with company scores
        aggregation_method: Aggregation method to use
        cta_file_path: Optional path to CTA file
        
    Returns:
        Coverage percentage
    """
    if cta_file_path is None:
        raise ValueError("A validated CTA file is required for portfolio coverage")
    config = local_cta_config(validate_cta(cta_file_path))
    portfolio_coverage_tvp = PortfolioCoverageTVP(config, cta_file_path=cta_file_path)
    coverage = portfolio_coverage_tvp.get_portfolio_coverage(
        amended_portfolio.copy(),
        aggregation_method
    )
    return coverage


def get_company_scores_summary(
    amended_portfolio: pd.DataFrame,
    time_frame: ETimeFrames = ETimeFrames.MID,
    scope: EScope = EScope.S1S2,
) -> pd.DataFrame:
    """
    Get summary of company scores for specific timeframe/scope.
    
    Args:
        amended_portfolio: DataFrame with all scores
        time_frame: Timeframe to filter by
        scope: Scope to filter by
        
    Returns:
        DataFrame with company scores
    """
    mask = (
        (amended_portfolio['time_frame'] == time_frame) &
        (amended_portfolio['scope'] == scope)
    )
    
    return amended_portfolio.loc[mask, [
        'company_name', 
        'company_id', 
        'sector',
        'region',
        'temperature_score',
        'investment_value',
    ]].copy()


def get_contributions_per_group(
    aggregated_scores,
    time_frame: ETimeFrames,
    scope: EScope,
    group_name: str,
) -> pd.DataFrame:
    """
    Get company contributions for a specific group.
    
    Args:
        aggregated_scores: Aggregated portfolio scores
        time_frame: Timeframe to analyze
        scope: Scope to analyze
        group_name: Name of the group (e.g., "Industrials-Europe")
        
    Returns:
        DataFrame with company contributions
    """
    # Access the grouped scores from aggregated data
    try:
        tf_key = time_frame.name.lower()
        scope_key = scope.name  # Scope keys are uppercase (e.g. S1S2S3)
        
        group_data = aggregated_scores.dict()[tf_key]
        if group_data and scope_key in group_data:
            contributions = group_data[scope_key].get('grouped', {}).get(group_name, {})
            if contributions:
                return pd.DataFrame(contributions.get('contributions', []))
    except Exception:
        pass
    
    return pd.DataFrame()


def collect_company_contributions(
    aggregated_portfolio,
    amended_portfolio: pd.DataFrame,
    time_frame: ETimeFrames,
    scope: EScope,
) -> pd.DataFrame:
    """
    Collect company-level contributions to the portfolio score.

    The contributions are taken from wwf-itr's aggregation result and are
    therefore calculated with the selected aggregation method
    (WATS, TETS, MOTS, EOTS, ECOTS, AOTS or ROTS).

    Args:
        aggregated_portfolio: Result of aggregate_portfolio_scores()
        amended_portfolio: DataFrame with company scores (used for company info)
        time_frame: Timeframe to analyze
        scope: Scope to analyze

    Returns:
        DataFrame sorted by contribution (descending) with columns including:
        - temperature_score:    the company's temperature score
        - contribution:         share of the portfolio score in % (sums to 100)
        - contribution_degrees: contribution in °C (sums to the portfolio score)
        - portfolio_percentage: share of invested capital in %
        plus company information from the portfolio (sector, region, investment_value, ...)
    """
    empty = pd.DataFrame(columns=[
        "company_name", "company_id", "temperature_score",
        "contribution", "contribution_degrees", "portfolio_percentage",
    ])

    # 1. Contributions according to the selected method, calculated by wwf-itr
    try:
        score_aggregation = aggregated_portfolio[time_frame.value][scope.name]
    except (KeyError, TypeError, AttributeError):
        return empty
    if score_aggregation is None or not score_aggregation.all.contributions:
        return empty

    contrib = pd.DataFrame(
        [c.model_dump() for c in score_aggregation.all.contributions]
    ).rename(columns={
        "contribution": "contribution_degrees",      # °C, sums to the portfolio score
        "contribution_relative": "contribution",     # %, sums to 100
    })

    # 2. Add company information from the portfolio. If a company appears on
    #    several rows (e.g. several ISINs), investment_value is summed, matching
    #    how the library consolidates the rows before aggregation.
    mask = (
        (amended_portfolio["time_frame"] == time_frame)
        & (amended_portfolio["scope"] == scope)
    )
    rows = amended_portfolio.loc[mask]
    info_cols = [c for c in rows.columns if c not in contrib.columns]
    if info_cols:
        agg = {c: ("sum" if c == "investment_value" else "first") for c in info_cols}
        info = rows.groupby("company_id", as_index=False, sort=False).agg(agg)
        df = contrib.merge(info, on="company_id", how="left")
    else:
        df = contrib

    # 3. Share of invested capital (independent of aggregation method)
    total_investment = df["investment_value"].sum() if "investment_value" in df.columns else 0
    if total_investment > 0:
        df["portfolio_percentage"] = df["investment_value"] / total_investment * 100
    else:
        df["portfolio_percentage"] = 0.0

    return df.sort_values("contribution", ascending=False).reset_index(drop=True)