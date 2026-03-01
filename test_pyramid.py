
"""
专门测试人口金字塔图功能
"""
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import pandas as pd
import numpy as np
from src.services.interactive_charts import InteractiveChartGenerator

def test_population_pyramid():
    """测试人口金字塔图生成"""
    print("=" * 60)
    print("测试人口金字塔图")
    print("=" * 60)
    
    # 创建人口数据
    sample_data = {
        '年龄段': ['0-14', '15-24', '25-34', '35-44', '45-54', '55-64', '65+'],
        '男性': [1200, 1100, 1000, 900, 800, 600, 400],
        '女性': [1150, 1050, 950, 850, 750, 650, 450]
    }
    df = pd.DataFrame(sample_data)
    
    print("\n测试数据:")
    print(df)
    
    generator = InteractiveChartGenerator(export_path="./data/exports/charts")
    
    # 生成人口金字塔图
    print("\n生成人口金字塔图...")
    try:
        fig = generator.create_population_pyramid(
            df=df,
            category_col='年龄段',
            left_col='男性',
            right_col='女性',
            left_label='男性',
            right_label='女性',
            title='测试人口金字塔'
        )
        
        # 检查图表数据
        print("\n图表 Trace 信息:")
        for i, trace in enumerate(fig.data):
            print(f"  Trace {i} ({trace.name}):")
            print(f"    x 值: {trace.x}")
            print(f"    y 值: {trace.y}")
            print(f"    方向: {trace.orientation}")
        
        # 保存图表
        filepath = generator.export_chart(fig, "test_pyramid", format="html")
        print(f"\n图表已保存到: {filepath}")
        
        return True
        
    except Exception as e:
        print(f"\n错误: {str(e)}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = test_population_pyramid()
    print("\n" + "=" * 60)
    if success:
        print("测试完成！请查看生成的图表检查显示效果。")
    else:
        print("测试失败！")
    print("=" * 60)
