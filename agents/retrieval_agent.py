from langchain.agents import AgentExecutor, create_tool_calling_agent
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from tools.retrieve_mentions_tool import retrieve_mentions
from services.llm import get_llm

llm = get_llm("chat", temperature=0)

tools = [retrieve_mentions]

prompt = ChatPromptTemplate.from_messages([
    ("human", "Use the tool to retrieve relevant mentions from the company review database.\n\n{input}"),
    MessagesPlaceholder("agent_scratchpad"),
])

agent = create_tool_calling_agent(
    llm=llm,
    tools=tools,
    prompt=prompt
)

agent_executor = AgentExecutor(agent=agent, tools=tools, verbose=True)
