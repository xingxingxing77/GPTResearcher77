#!/usr/bin/env python3

import asyncio
import logging
import os
from typing import Dict, List, Any

import pytest

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

GITHUB_TOKEN = os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN")
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY")
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY")

def get_mcp_config():
    return [
        {
            "name": "tavily",
            "command": "npx",
            "args": ["-y", "tavily-mcp@0.1.2"],
            "env": {
                "TAVILY_API_KEY": TAVILY_API_KEY
            }
        }
    ]

def get_github_mcp_config():
    return [
        {
            "name": "github",
            "command": "npx",
            "args": ["-y", "@modelcontextprotocol/server-github"],
            "env": {
                "GITHUB_PERSONAL_ACCESS_TOKEN": GITHUB_TOKEN
            }
        }
    ]

def setup_environment():
    required_vars = {
        "GITHUB_PERSONAL_ACCESS_TOKEN": GITHUB_TOKEN,
        "OPENAI_API_KEY": OPENAI_API_KEY,
        "TAVILY_API_KEY": TAVILY_API_KEY
    }
    
    missing_vars = []
    
    for var_name, var_value in required_vars.items():
        if not var_value:
            missing_vars.append(var_name)
    
    if missing_vars:
        print("❌ Missing required environment variables:")
        for var in missing_vars:
            print(f"   • {var}")
        print("\nPlease set these environment variables before running the test:")
        print("   export GITHUB_PERSONAL_ACCESS_TOKEN='your_github_token'")
        print("   export OPENAI_API_KEY='your_openai_key'")
        print("   export TAVILY_API_KEY='your_tavily_key'")
        return False
    
    print("✅ All required environment variables are set")
    return True

@pytest.mark.live
@pytest.mark.asyncio
async def test_web_search_mcp():
    print("\n🌐 Testing Web Search MCP Integration")
    print("=" * 50)
    
    try:
        from gpt_researcher import GPTResearcher
        
        mcp_configs = get_mcp_config()
        
        query = "What is the latest updates in the NBA playoffs?"
        researcher = GPTResearcher(
            query=query,
            mcp_configs=mcp_configs
        )
        
        print("✅ GPTResearcher initialized with web search MCP")
        print(f"🔧 MCP servers configured: {len(mcp_configs)} (Tavily)")
        print(f"📝 Query: {query}")
        
        print("🚀 Starting web search research...")
        context = await researcher.conduct_research()
        
        print(f"📊 Web search research completed!")
        print(f"📈 Context collected: {len(str(context)) if context else 0} chars")
        
        print("📝 Generating report...")
        report = await researcher.write_report()
        
        print(f"✅ Report generated successfully!")
        print(f"📄 Report length: {len(report)} characters")
        
        filename = "../test_web_search_mcp_report.md"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"# Test Report: Web Search MCP Integration\n\n")
            f.write(f"**Query:** {researcher.query}\n\n")
            f.write(f"**MCP Server:** Tavily (Web Search)\n\n")
            f.write(f"**Generated Report:**\n\n")
            f.write(report)
        
        print(f"💾 Test report saved to: {filename}")
        
        print(f"\n📋 Web Search MCP Test Summary:")
        print(f"   • News query processed successfully")
        print(f"   • Context gathered: {len(str(context)):,} chars")
        print(f"   • Report generated: {len(report):,} chars")
        print(f"   • Cost: ${researcher.get_costs():.4f}")
        print(f"   • Saved to: {filename}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error in web search MCP test: {e}")
        logger.exception("Web search MCP test error:")
        return False

@pytest.mark.live
@pytest.mark.asyncio
async def test_github_mcp():
    print("\n🐙 Testing GitHub MCP Integration")
    print("=" * 50)
    
    try:
        from gpt_researcher import GPTResearcher
        
        mcp_configs = get_github_mcp_config()
        
        query = "What are the key features and implementation of React's useState hook? How has it evolved in recent versions?"
        researcher = GPTResearcher(
            query=query,
            mcp_configs=mcp_configs
        )
        
        print("✅ GPTResearcher initialized with GitHub MCP")
        print(f"🔧 MCP servers configured: {len(mcp_configs)} (GitHub)")
        print(f"📝 Query: {query}")
        
        print("🚀 Starting GitHub code research...")
        context = await researcher.conduct_research()
        
        print(f"📊 GitHub research completed!")
        print(f"📈 Context collected: {len(str(context)) if context else 0} chars")
        
        print("📝 Generating report...")
        report = await researcher.write_report()
        
        print(f"✅ Report generated successfully!")
        print(f"📄 Report length: {len(report)} characters")
        
        filename = "../test_github_mcp_report.md"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(f"# Test Report: GitHub MCP Integration\n\n")
            f.write(f"**Query:** {researcher.query}\n\n")
            f.write(f"**MCP Server:** GitHub (Code Repository)\n\n")
            f.write(f"**Generated Report:**\n\n")
            f.write(report)
        
        print(f"💾 Test report saved to: {filename}")
        
        print(f"\n📋 GitHub MCP Test Summary:")
        print(f"   • Code query processed successfully")
        print(f"   • Context gathered: {len(str(context)):,} chars")
        print(f"   • Report generated: {len(report):,} chars")
        print(f"   • Cost: ${researcher.get_costs():.4f}")
        print(f"   • Saved to: {filename}")
        
        return True
        
    except Exception as e:
        print(f"❌ Error in GitHub MCP test: {e}")
        logger.exception("GitHub MCP test error:")
        return False

async def main():
    print("🚀 Testing MCP Integration with GPT Researcher")
    print("=" * 50)
    
    if not setup_environment():
        print("\n❌ Environment setup failed. Please check your configuration.")
        return
    
    print("✅ Environment setup complete")
    
    test_results = []
    
    print("\n🌐 Running Web Search MCP Test (Tavily)")
    result1 = await test_web_search_mcp()
    test_results.append(("Web Search MCP", result1))
    
    print("\n🐙 Running GitHub MCP Test")
    result2 = await test_github_mcp()
    test_results.append(("GitHub MCP", result2))
    
    print("\n📊 Test Results Summary")
    print("=" * 30)
    
    passed = 0
    total = len(test_results)
    
    for test_name, passed_test in test_results:
        status = "✅ PASSED" if passed_test else "❌ FAILED"
        print(f"  {test_name}: {status}")
        if passed_test:
            passed += 1
    
    print(f"\nOverall: {passed}/{total} tests passed")
    
    if passed == total:
        print("🎉 All MCP integration tests completed successfully!")
        print("⚡ Both Web Search (news) and GitHub (code) MCP servers work seamlessly!")
    else:
        print("⚠️ Some tests failed. Check the output above for details.")

if __name__ == "__main__":
    print("🔧 MCP Integration Tests")
    print("=" * 30)
    print("Testing Web Search (Tavily) and GitHub MCP integrations with optimal default settings.")
    print()
    
    asyncio.run(main()) 