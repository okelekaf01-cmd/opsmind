"""
测试交互式图表和智能推荐功能
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
import numpy as np
from src.services.interactive_charts import InteractiveChartGenerator
from src.services.chart_recommender import ChartRecommender


def test_interactive_charts():
    """测试交互式图表生成"""
    print("=" * 60)
    print("测试交互式图表生成器")
    print("=" * 60)
    
    sample_data = {
        '日期': pd.date_range('2024-01-01', periods=30, freq='D'),
        '销售额': np.random.randint(1000, 5000, 30),
        '访问量': np.random.randint(500, 2000, 30),
        '转化率': np.random.uniform(0.1, 0.3, 30),
        '渠道': np.random.choice(['直接', '搜索', '广告', '社交'], 30),
    }
    df = pd.DataFrame(sample_data)
    
    generator = InteractiveChartGenerator(export_path="./data/exports/charts")
    
    chart_types = ["histogram", "scatter", "line", "bar", "pie", "boxplot", "heatmap"]
    
    print("\n生成图表中...")
    results = generator.generate_all_charts(df, chart_types, export=False)
    
    print(f"\n成功生成 {len(results['figures'])} 个图表:")
    for chart_type, fig in results['figures'].items():
        print(f"  ✓ {chart_type}")
    
    if results['errors']:
        print(f"\n错误:")
        for err in results['errors']:
            print(f"  ✗ {err}")
    
    return len(results['figures']) > 0


def test_chart_recommender():
    """测试智能推荐引擎"""
    print("\n" + "=" * 60)
    print("测试智能推荐引擎")
    print("=" * 60)
    
    sample_data = {
        '日期': pd.date_range('2024-01-01', periods=100, freq='D'),
        '销售额': np.random.randint(1000, 5000, 100),
        '访问量': np.random.randint(500, 2000, 100),
        '转化率': np.random.uniform(0.1, 0.3, 100),
        '渠道': np.random.choice(['直接', '搜索', '广告', '社交'], 100),
        '地区': np.random.choice(['华东', '华南', '华北', '西南'], 100),
    }
    df = pd.DataFrame(sample_data)
    
    recommender = ChartRecommender(use_llm=False)
    
    print("\n1. 分析数据特征...")
    features = recommender.analyze_data(df)
    print(f"   行数: {features.row_count}")
    print(f"   数值列: {features.numeric_cols}")
    print(f"   分类列: {features.categorical_cols}")
    print(f"   强相关性: {features.has_strong_correlations}")
    
    print("\n2. 推荐图表...")
    recommendations = recommender.recommend_charts(df, "分析销售数据")
    print(recommender.get_recommendation_summary(recommendations))
    
    print("\n3. 推荐表格...")
    tables = recommender.recommend_tables(df)
    for t in tables:
        print(f"   - {t.table_type}: {t.reason}")
    
    return len(recommendations) > 0


def test_integration():
    """测试集成功能"""
    print("\n" + "=" * 60)
    print("测试集成功能")
    print("=" * 60)
    
    from src.services.pandas_ai_service import DataAnalysisEngine
    
    sample_data = {
        '日期': pd.date_range('2024-01-01', periods=50, freq='D'),
        '销售额': np.random.randint(1000, 5000, 50),
        '访问量': np.random.randint(500, 2000, 50),
        '转化率': np.random.uniform(0.1, 0.3, 50),
        '渠道': np.random.choice(['直接', '搜索', '广告'], 50),
    }
    df = pd.DataFrame(sample_data)
    
    test_file = "./data/uploads/test_data.csv"
    os.makedirs(os.path.dirname(test_file), exist_ok=True)
    df.to_csv(test_file, index=False)
    
    engine = DataAnalysisEngine(
        save_charts=True,
        use_interactive=True,
        use_smart_recommend=True
    )
    
    print("\n执行分析...")
    result = engine.analyze(test_file, "分析销售数据的分布情况")
    
    print(f"\n状态: {result['status']}")
    print(f"图表类型: {result.get('chart_types', [])}")
    print(f"交互式图表数: {len(result.get('interactive_charts', {}))}")
    print(f"推荐数: {len(result.get('chart_recommendations', []))}")
    
    if result.get('chart_recommendations'):
        print("\n推荐详情:")
        for rec in result['chart_recommendations']:
            print(f"  - {rec['chart_type']}: {rec['score']:.0%}")
    
    return result['status'] == 'success'


if __name__ == "__main__":
    print("\n" + "=" * 60)
    print("OpsMind 高级数据可视化 - 功能测试")
    print("=" * 60)
    
    results = []
    
    results.append(("交互式图表", test_interactive_charts()))
    results.append(("智能推荐", test_chart_recommender()))
    results.append(("集成测试", test_integration()))
    
    print("\n" + "=" * 60)
    print("测试结果汇总")
    print("=" * 60)
    
    for name, passed in results:
        status = "✓ 通过" if passed else "✗ 失败"
        print(f"  {name}: {status}")
    
    all_passed = all(r[1] for r in results)
    print("\n" + ("🎉 所有测试通过！" if all_passed else "❌ 部分测试失败"))
